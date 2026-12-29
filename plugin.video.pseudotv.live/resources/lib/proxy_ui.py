"""Embedded Web Manager HTML/CSS/JS template for MemProxyServer."""

_WEB_MANAGER_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>PseudoTV Live | Manager</title>
<style>
  :root { --bg-dark:#002b4d; --bg-light:#005a92; --panel:rgba(0,18,36,0.62); --input-bg:#123d61; --border:rgba(255,255,255,0.22); --accent:#5dade2; --green:#27ae60; --red:#e74c3c; --text:#ffffff; --muted:rgba(255,255,255,0.65); --epg-bg:#00182b; --epg-prog:#003b64; }
  * { scrollbar-width: thin; scrollbar-color: rgba(93,173,226,0.5) rgba(0,18,36,0.35); }
  ::-webkit-scrollbar { width: 8px; height: 8px; }
  ::-webkit-scrollbar-track { background: rgba(0,18,36,0.4); border-radius: 6px; }
  ::-webkit-scrollbar-thumb { background: rgba(93,173,226,0.42); border-radius: 6px; border: 1px solid rgba(255,255,255,0.12); }
  ::-webkit-scrollbar-thumb:hover { background: var(--accent); }
  ::-webkit-scrollbar-corner { background: transparent; }
  * { box-sizing: border-box; }
  body { font-family: 'Segoe UI', system-ui, sans-serif; background: linear-gradient(135deg, rgba(0,40,72,0.52), rgba(0,18,36,0.72)), url('https://github.com/PseudoTV/PseudoTV_Artwork/blob/master/PseudoTV%20Live/Flat/pstvlBackground.png?raw=true') center/cover fixed no-repeat; background-color: #031526; color: var(--text); margin: 0; padding: 0; min-height: 100vh; -webkit-font-smoothing: antialiased; }
  .banner { text-align: center; padding: 16px 16px 6px; }
  .banner img { max-height: 54px; filter: drop-shadow(0 6px 14px rgba(0,0,0,0.55)); transition: transform .2s ease; }
  .banner img:hover { transform: scale(1.02); }
  header { max-width: 1400px; margin: 0 auto; padding: 8px 22px 12px; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; }
  header h1 { margin: 0; font-size: 1.1rem; font-weight: 600; display: flex; align-items: center; gap: 10px; color: var(--muted); }
  .pill { background: rgba(93,173,226,0.18); color: var(--accent); border: 1px solid var(--accent); padding: 2px 10px; border-radius: 12px; font-size: 0.74rem; font-weight: 700; letter-spacing: 0.5px; }
  .tabs { max-width: 1400px; margin: 0 auto -1px; display: flex; gap: 5px; padding: 0 22px; overflow-x: auto; scroll-snap-type: x proximity; position: relative; z-index: 2; }
  .tab { padding: 10px 18px; border-radius: 8px 8px 0 0; cursor: pointer; color: var(--muted); font-weight: 600; font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.6px; white-space: nowrap; scroll-snap-align: start; background: rgba(0,0,0,0.35); border: 1px solid var(--border); border-bottom: none; transition: background .15s, color .15s, box-shadow .15s; }
  .tab:hover { color: var(--text); background: rgba(0,0,0,0.48); }
  .tab.active { background: var(--panel); color: var(--text); border-top: 2px solid var(--accent); padding-bottom: 11px; box-shadow: 0 -3px 12px rgba(93,173,226,0.16); }
  .inst-tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; align-items: center; }
  .inst-tab { background: rgba(0,0,0,0.34); border: 1px solid var(--border); color: var(--muted); border-radius: 16px; padding: 5px 12px; font-size: 0.78rem; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; transition: all .15s ease; }
  .inst-tab:hover { color: var(--text); border-color: var(--accent); transform: translateY(-1px); }
  .inst-tab.active { background: rgba(93,173,226,0.22); border-color: var(--accent); color: #fff; box-shadow: 0 2px 10px rgba(93,173,226,0.2); }
  .inst-dot { display: inline-block; width: 9px; height: 9px; border-radius: 50%; flex-shrink: 0; }
  .inst-dot.online { background: var(--green); box-shadow: 0 0 6px var(--green); }
  .inst-dot.offline, .inst-dot.error { background: var(--red); box-shadow: 0 0 6px var(--red); }
  .inst-dot.unknown { background: #7f8c8d; }
  main { padding: 0 22px 48px; max-width: 1400px; margin: 0 auto; position: relative; z-index: 1; }
  .shell { background: rgba(6, 32, 56, 0.94); backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px); border: 1px solid var(--border); border-radius: 0 12px 12px 12px; padding: 20px; box-shadow: inset 0 1px 0 rgba(255,255,255,0.06), 0 18px 44px rgba(0,0,0,0.55); }
  .pane { display: none; }
  .pane.active { display: block; animation: paneIn .16s ease-out; }
  @keyframes paneIn { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: translateY(0); } }
  body.instance-offline #pane-channels,
  body.instance-offline #pane-guide,
  body.instance-offline #pane-dvr,
  body.instance-offline #pane-seasonal,
  body.instance-offline #pane-backup,
  body.instance-offline #stats,
  body.instance-offline #rebuildAllBtn {
    opacity: 0.42;
    filter: grayscale(0.85);
    pointer-events: none;
    user-select: none;
  }
  .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 10px; margin-bottom: 12px; }
  .stat-card { background: linear-gradient(145deg, rgba(0,38,68,0.68), rgba(0,18,36,0.72)); border: 1px solid var(--border); border-radius: 10px; padding: 10px 14px; display: flex; flex-direction: column; gap: 3px; transition: transform .15s ease, border-color .15s ease; font-variant-numeric: tabular-nums; }
  .stat-card:hover { transform: translateY(-2px); border-color: rgba(93,173,226,0.55); }
  .stat-k { font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.7px; color: var(--muted); font-weight: 700; }
  .stat-v { font-size: 1.05rem; font-weight: 700; color: #fff; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .stat-sub { font-size: 0.74rem; color: var(--muted); }
  .warn-banner { display: none; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; background: rgba(245,176,65,0.14); border: 1px solid rgba(245,176,65,0.5); color: #fdebd0; border-radius: 8px; padding: 9px 13px; margin-bottom: 14px; font-size: 0.82rem; line-height: 1.4; }
  .card { background: rgba(0,0,0,0.28); border: 1px solid var(--border); border-radius: 8px; padding: 10px 14px; font-size: 0.86rem; }
  .card b { color: var(--accent); }
  .toolbar { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 14px; }
  input, select, textarea { background: var(--input-bg); color: var(--text); border: 1px solid var(--border); padding: 8px 11px; border-radius: 6px; font-size: 0.88rem; outline: none; transition: border-color .15s, box-shadow .15s; }
  input:focus, select:focus, textarea:focus { border-color: var(--accent); box-shadow: 0 0 0 2px rgba(93,173,226,0.24); }
  input::placeholder { color: rgba(255,255,255,0.48); }
  button { background: var(--green); color: #fff; border: 0; padding: 8px 14px; border-radius: 6px; cursor: pointer; font-weight: 600; font-size: 0.84rem; transition: opacity .15s, transform .1s, box-shadow .15s; }
  button:hover { opacity: 0.92; }
  button:active { transform: translateY(1px); }
  button:focus-visible { outline: none; box-shadow: 0 0 0 2px rgba(93,173,226,0.5); }
  button.sec { background: rgba(0,0,0,0.38); border: 1px solid var(--border); color: var(--text); }
  button.blue { background: var(--accent); color: #001a2d; }
  button.danger { background: var(--red); }
  table { width: 100%; border-collapse: collapse; background: rgba(0,0,0,0.22); border-radius: 8px; overflow: hidden; border: 1px solid var(--border); }
  #pane-channels table { overflow: visible; }
  #pane-channels thead th { position: sticky; top: 44px; z-index: 5; background: #041d36; }
  th, td { padding: 10px 12px; border-bottom: 1px solid rgba(255,255,255,0.1); text-align: left; font-size: 0.87rem; vertical-align: middle; }
  th { background: rgba(0,0,0,0.35); font-size: 0.74rem; text-transform: uppercase; color: var(--accent); letter-spacing: 0.6px; }
  tbody tr:nth-child(even) td { background: rgba(255,255,255,0.035); }
  tr:hover td { background: rgba(93,173,226,0.09); }
  .logo-sm { width: 42px; height: 30px; object-fit: contain; vertical-align: middle; margin-right: 10px; background: rgba(0,0,0,0.25); border-radius: 4px; padding: 2px; }
  .badge { background: rgba(0,0,0,0.35); border: 1px solid rgba(255,255,255,0.16); padding: 2px 8px; border-radius: 10px; font-size: 0.74rem; color: var(--muted); }
  .badge.err { background: rgba(231,76,60,0.25); border-color: var(--red); color: #ff9f96; }
  .epg-row { display: flex; align-items: stretch; border-bottom: 1px solid rgba(255,255,255,0.1); background: var(--epg-bg); }
  .epg-ch { width: 195px; flex-shrink: 0; padding: 10px; border-right: 1px solid var(--border); font-weight: 600; font-size: 0.85rem; display: flex; align-items: center; background: rgba(0,0,0,0.28); }
  .epg-track { display: flex; flex: 1; overflow-x: auto; gap: 5px; padding: 6px; }
  .epg-cell { background: var(--epg-prog); border: 1px solid rgba(255,255,255,0.16); border-radius: 6px; padding: 7px 10px; min-width: 155px; cursor: pointer; overflow: hidden; border-left: 4px solid rgba(255,255,255,0.22); }
  .epg-cell:hover { border-color: var(--accent); filter: brightness(1.15); }
  .epg-cell.unavail { background: rgba(231,76,60,0.2); border-color: var(--red); border-left-color: var(--red); }
  .epg-cell[data-gid="0x10"], .epg-program[data-gid="0x10"] { background: #1d4e89; border-left-color: #5dade2; }
  .epg-cell[data-gid="0x20"], .epg-program[data-gid="0x20"] { background: #145a5a; border-left-color: #48c9b0; }
  .epg-cell[data-gid="0x30"], .epg-program[data-gid="0x30"] { background: #5b2c6f; border-left-color: #bb8fce; }
  .epg-cell[data-gid="0x40"], .epg-program[data-gid="0x40"] { background: #1e6b3a; border-left-color: #58d68d; }
  .epg-cell[data-gid="0x50"], .epg-program[data-gid="0x50"] { background: #875a12; border-left-color: #f5b041; }
  .epg-cell[data-gid="0x60"], .epg-program[data-gid="0x60"] { background: #7b245c; border-left-color: #f1948a; }
  .epg-cell[data-gid="0x70"], .epg-program[data-gid="0x70"] { background: #4a3569; border-left-color: #a569bd; }
  .epg-cell[data-gid="0x80"], .epg-program[data-gid="0x80"] { background: #3b5343; border-left-color: #82e0aa; }
  .epg-cell[data-gid="0x90"], .epg-program[data-gid="0x90"] { background: #1b4f72; border-left-color: #5499c7; }
  .epg-cell[data-gid="0xA0"], .epg-program[data-gid="0xA0"] { background: #6e4e1e; border-left-color: #eb984e; }
  .epg-cell[data-gid="0xB0"], .epg-program[data-gid="0xB0"] { background: #7b241c; border-left-color: #f1948a; }
  .epg-outer { position: relative; border: 1px solid var(--border); border-radius: 8px; height: 560px; overflow: auto; background: var(--epg-bg); }
  .epg-table { display: flex; flex-direction: column; width: fit-content; min-width: 100%; position: relative; }
  .epg-header-row { display: flex; position: sticky; top: 0; z-index: 20; background: #003355; height: 34px; border-bottom: 1px solid var(--border); }
  .epg-corner { width: 195px; flex-shrink: 0; background: #002b4d; border-right: 2px solid var(--accent); position: sticky; left: 0; z-index: 21; display: flex; align-items: center; padding: 0 10px; font-size: 0.72rem; font-weight: 700; color: var(--accent); text-transform: uppercase; letter-spacing: 0.6px; }
  .time-slots-container { display: flex; }
  .time-slot { width: 170px; flex-shrink: 0; border-right: 1px solid rgba(255,255,255,0.12); display: flex; align-items: center; padding-left: 8px; font-size: 0.74rem; font-weight: 600; color: var(--text); box-sizing: border-box; }
  .epg-data-row { display: flex; height: 58px; border-bottom: 1px solid rgba(255,255,255,0.1); }
  .epg-channel-name { width: 195px; flex-shrink: 0; background: #002b4d; border-right: 2px solid var(--accent); position: sticky; left: 0; z-index: 10; display: flex; align-items: center; gap: 8px; padding: 0 10px; box-sizing: border-box; }
  .epg-channel-name img { width: 32px; height: 24px; object-fit: contain; border-radius: 4px; background: rgba(0,0,0,0.28); flex-shrink: 0; padding: 1px; }
  .epg-ch-label { min-width: 0; }
  .epg-ch-num { font-size: 0.65rem; color: var(--accent); font-weight: 700; }
  .epg-ch-title { font-size: 0.78rem; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .epg-programs-container { position: relative; height: 100%; }
  .epg-program { position: absolute; height: 84%; top: 8%; background: var(--epg-prog); border: 1px solid rgba(255,255,255,0.16); border-left: 4px solid rgba(255,255,255,0.28); padding: 4px 7px; font-size: 0.74rem; overflow: hidden; border-radius: 5px; color: #fff; cursor: pointer; white-space: nowrap; text-overflow: ellipsis; box-sizing: border-box; display: flex; flex-direction: column; justify-content: center; }
  .epg-program:hover { filter: brightness(1.18); border-color: var(--accent); z-index: 3; }
  .epg-program.unavail { background: rgba(231,76,60,0.22); border-color: var(--red); border-left-color: var(--red); }
  .epg-program .epg-pm { font-size: 0.66rem; color: rgba(255,255,255,0.75); overflow: hidden; text-overflow: ellipsis; }
  .now-timebar { position: absolute; top: 0; bottom: 0; width: 2px; background: #e74c3c; z-index: 15; pointer-events: none; }
  .now-head { position: sticky; top: 4px; background: #e74c3c; color: #fff; font-size: 0.64rem; font-weight: 700; padding: 1px 5px; border-radius: 3px; transform: translateX(-50%); width: fit-content; }
  .epg-legend { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; font-size: 0.74rem; }
  .epg-leg-chip { display: inline-flex; align-items: center; gap: 5px; padding: 2px 8px; border-radius: 10px; background: rgba(0,0,0,0.3); border: 1px solid rgba(255,255,255,0.12); color: var(--muted); }
  .epg-leg-dot { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }
  .epg-det-top { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding-bottom: 10px; border-bottom: 1px solid rgba(255,255,255,0.14); margin-bottom: 14px; flex-wrap: wrap; }
  .epg-det-ch { display: flex; align-items: center; gap: 8px; font-weight: 600; font-size: 0.9rem; }
  .epg-det-body { display: grid; grid-template-columns: 170px 1fr; gap: 16px; align-items: start; }
  @media (max-width: 600px) { .epg-det-body { grid-template-columns: 1fr; } }
  .epg-det-thumb { width: 100%; max-height: 240px; object-fit: contain; border-radius: 8px; border: 1px solid var(--border); background: rgba(0,0,0,0.45); box-shadow: 0 8px 20px rgba(0,0,0,0.45); }
  .epg-det-title { margin: 0 0 4px; font-size: 1.2rem; font-weight: 700; color: #fff; }
  .epg-det-sub { font-size: 0.88rem; color: var(--accent); font-weight: 600; margin-bottom: 8px; }
  .epg-det-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
  .epg-det-plot { font-size: 0.86rem; line-height: 1.48; color: rgba(255,255,255,0.88); background: rgba(0,0,0,0.28); border: 1px solid rgba(255,255,255,0.12); border-radius: 6px; padding: 10px 12px; max-height: 150px; overflow-y: auto; }
  .epg-det-msg { margin-top: 10px; padding: 8px 11px; border-radius: 6px; font-size: 0.83rem; display: none; background: rgba(39,174,96,0.22); border: 1px solid var(--green); color: #d4f7e0; }
  .epg-t { font-weight: 600; font-size: 0.84rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .epg-m { color: var(--muted); font-size: 0.74rem; margin-top: 3px; }
  .modal-bg { position: fixed; inset: 0; background: rgba(0,0,0,0.75); display: none; align-items: center; justify-content: center; z-index: 50; padding: 16px; }
  .modal-bg.open { display: flex; }
  .modal { background: linear-gradient(180deg, #003b66 0%, #00203a 100%); border: 1px solid var(--accent); border-radius: 10px; width: 100%; max-width: 700px; max-height: 90vh; overflow-y: auto; padding: 20px 22px; box-shadow: 0 22px 54px rgba(0,0,0,0.75); }
  .modal h2 { margin: 0 0 14px; font-size: 1.1rem; color: var(--accent); }
  #editorModal .modal { max-width: 980px; max-height: 94vh; padding: 16px 20px; }
  #editorModal h2 { margin: 0 0 10px; }
  #editorModal .field { margin-bottom: 6px; gap: 3px; }
  .ed-sec { background: rgba(0,14,28,0.34); border: 1px solid rgba(255,255,255,0.12); border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; }
  .ed-sec-hd { font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.8px; color: var(--accent); font-weight: 700; margin: 0 0 8px; display: flex; justify-content: space-between; align-items: center; }
  .ed-sub-hd { font-size: 0.68rem; text-transform: uppercase; letter-spacing: 0.7px; color: var(--muted); font-weight: 700; margin: 10px 0 6px; padding-top: 8px; border-top: 1px solid rgba(255,255,255,0.08); }
  #editorModal .tag-list { min-height: 0; padding: 4px 6px; }
  #editorModal input, #editorModal select { padding: 6px 9px; font-size: 0.84rem; }
  #editorModal .toolbar { margin-bottom: 0; }
  .modal label[title], #sys-sub-settings label[title] { cursor: help; }
  .modal label[title]::after, #sys-sub-settings label[title]::after { content: " \\24D8"; font-size: 0.78em; opacity: 0.55; }
  .lib-tree { max-height: 210px; overflow-y: auto; background: rgba(0,0,0,0.26); border: 1px solid var(--border); border-radius: 6px; padding: 6px; }
  .lib-grp { border-bottom: 1px solid rgba(255,255,255,0.08); padding: 2px 0; }
  .lib-grp:last-child { border-bottom: none; }
  .lib-grp summary { cursor: pointer; padding: 5px 6px; font-size: 0.82rem; font-weight: 600; color: var(--accent); user-select: none; list-style: none; display: flex; justify-content: space-between; align-items: center; }
  .lib-grp summary::before { content: '▸ '; font-size: 0.78rem; margin-right: 4px; }
  .lib-grp[open] summary::before { content: '▾ '; }
  .lib-grp summary span.cnt { color: var(--muted); font-weight: 400; font-size: 0.74rem; }
  .lib-items { display: flex; flex-wrap: wrap; gap: 5px; padding: 4px 6px 8px 14px; }
  .lib-item { background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.14); color: var(--text); border-radius: 5px; padding: 4px 9px; font-size: 0.78rem; cursor: pointer; text-align: left; }
  .lib-item:hover { border-color: var(--accent); background: rgba(93,173,226,0.2); }
  .tag-list { display: flex; flex-wrap: wrap; gap: 6px; min-height: 38px; padding: 7px; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; align-items: center; }
  .path-tag { display: inline-flex; align-items: center; gap: 6px; background: rgba(93,173,226,0.16); border: 1px solid var(--accent); color: var(--text); border-radius: 14px; padding: 3px 10px; font-size: 0.78rem; max-width: 100%; }
  .path-tag .tag-num { color: var(--accent); font-weight: 700; }
  .path-tag .tag-txt { font-family: monospace; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 340px; }
  .path-tag .tag-x { background: transparent; border: 0; color: var(--muted); padding: 0 2px; font-size: 0.95rem; line-height: 1; cursor: pointer; }
  .path-tag .tag-x:hover { color: var(--red); }
  .tag { display: inline-flex; align-items: center; gap: 6px; background: rgba(93,173,226,0.18); border: 1px solid rgba(93,173,226,0.55); color: var(--text); border-radius: 999px; padding: 3px 10px; font-size: 0.78rem; font-weight: 500; }
  .tag button { background: transparent; border: 0; color: var(--muted); padding: 0 2px; font-size: 0.95rem; line-height: 1; cursor: pointer; font-weight: 700; }
  .tag button:hover { color: var(--red); }
  .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 10px; }
  .grid3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 10px; margin-bottom: 8px; }
  .grid4 { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 8px; }
  .ms-drop { position: relative; }
  .ms-btn { width: 100%; background: var(--input-bg); color: var(--text); border: 1px solid var(--border); padding: 8px 11px; border-radius: 6px; font-size: 0.88rem; text-align: left; display: flex; justify-content: space-between; align-items: center; cursor: pointer; font-weight: 400; }
  .ms-btn:hover { opacity: 1; border-color: var(--accent); }
  .ms-menu { display: none; position: absolute; left: 0; right: 0; top: calc(100% + 4px); z-index: 80; background: #00233f; border: 1px solid var(--accent); border-radius: 6px; padding: 6px 8px; box-shadow: 0 12px 28px rgba(0,0,0,0.65); flex-direction: column; gap: 5px; max-height: 220px; overflow-y: auto; }
  .ms-menu.open { display: flex; }
  .ms-menu label { display: flex; align-items: center; gap: 7px; font-size: 0.82rem; color: var(--text); text-transform: none; letter-spacing: 0; cursor: pointer; margin: 0; }
  .ms-menu input[type=checkbox] { width: auto; flex: 0 0 auto; }
  .day-checks { display: flex; flex-wrap: wrap; gap: 6px; padding-top: 2px; }
  .day-chk { display: inline-flex; align-items: center; gap: 5px; background: var(--input-bg); border: 1px solid var(--border); border-radius: 6px; padding: 5px 9px; font-size: 0.8rem; color: var(--text) !important; text-transform: none !important; letter-spacing: 0 !important; cursor: pointer; margin: 0; user-select: none; }
  .day-chk:has(input:checked) { background: rgba(93,173,226,0.2); border-color: var(--accent); }
  .day-chk input[type=checkbox] { width: auto; flex: 0 0 auto; margin: 0; accent-color: var(--accent); cursor: pointer; }
  .field { display: flex; flex-direction: column; gap: 4px; margin-bottom: 10px; }
  .field label { font-size: 0.73rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.5px; }
  .hint { font-size: 0.74rem; color: var(--muted); line-height: 1.35; }
  .vig-preview { position: relative; width: 100%; aspect-ratio: 16 / 9; border-radius: 6px; overflow: hidden; border: 1px solid var(--border); background: linear-gradient(135deg, #1b4f72 0%, #2e86c1 35%, #5b2c6f 68%, #1e6b3a 100%); margin-top: 6px; display: flex; align-items: center; justify-content: center; }
  .vig-preview.off { background: rgba(0,0,0,0.3); opacity: 0.72; }
  .vig-preview img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: fill; pointer-events: none; }
  .vig-preview .vig-label { position: relative; z-index: 2; background: rgba(0,0,0,0.68); border: 1px solid rgba(255,255,255,0.18); color: var(--text); padding: 2px 8px; border-radius: 10px; font-size: 0.7rem; font-weight: 600; pointer-events: none; }
  .vig-night-btn { position: absolute; right: 6px; bottom: 6px; z-index: 3; background: rgba(0,0,0,0.72); border: 1px solid rgba(255,255,255,0.28); color: var(--text); padding: 2px 7px; border-radius: 10px; font-size: 0.68rem; font-weight: 600; cursor: pointer; }
  .vig-night-btn:hover { border-color: var(--accent); color: var(--accent); }
  .codebox { background: rgba(0,0,0,0.45); border: 1px solid var(--border); padding: 9px 11px; border-radius: 6px; font-family: monospace; font-size: 0.82rem; word-break: break-all; }
  .kv-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; }
  .kv-item { background: rgba(0,0,0,0.34); border: 1px solid rgba(255,255,255,0.1); border-radius: 6px; padding: 8px 10px; }
  .kv-item .k { font-size: 0.7rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.4px; }
  .kv-item .v { font-size: 0.92rem; font-weight: 600; color: var(--text); margin-top: 2px; word-break: break-word; }
  .ram-bar { height: 10px; border-radius: 6px; background: rgba(0,0,0,0.45); overflow: hidden; display: flex; margin: 10px 0 6px; border: 1px solid rgba(255,255,255,0.12); }
  .cal-grid { display: grid; grid-template-columns: repeat(7, 1fr); gap: 6px; }
  .cal-head { text-align: center; font-size: 0.75rem; font-weight: 700; color: var(--accent); padding: 6px 0; text-transform: uppercase; }
  .cal-cell { background: rgba(0,0,0,0.3); border: 1px solid rgba(255,255,255,0.12); border-radius: 7px; padding: 7px 8px; min-height: 78px; cursor: pointer; display: flex; flex-direction: column; justify-content: space-between; transition: border-color .15s; }
  .cal-cell:hover { border-color: var(--accent); background: rgba(93,173,226,0.12); }
  .cal-cell.dim { opacity: 0.42; }
  .cal-cell.custom { border-color: var(--green); background: rgba(46,160,67,0.16); }
  .cal-cell.today { box-shadow: inset 0 0 0 2px var(--accent); }
  .cal-date { font-size: 0.76rem; font-weight: 700; color: var(--muted); display: flex; justify-content: space-between; align-items: center; gap: 4px; }
  .cal-icon { width: 28px; height: 28px; object-fit: contain; border-radius: 4px; background: rgba(0,0,0,0.25); padding: 2px; flex-shrink: 0; }
  .cal-name { font-size: 0.78rem; font-weight: 600; color: var(--text); margin-top: 4px; line-height: 1.25; }
  .cal-kw { font-size: 0.68rem; color: var(--accent); margin-top: 3px; }
  .wiki-layout { display: grid; grid-template-columns: 270px 1fr; gap: 14px; align-items: start; }
  .wiki-layout > * { min-width: 0; }
  @media (max-width: 860px) { .wiki-layout { grid-template-columns: 1fr; } }
  .wiki-nav { display: flex; flex-direction: column; gap: 4px; }
  .wiki-nav-cat { font-size: 0.68rem; text-transform: uppercase; letter-spacing: 0.7px; color: var(--accent); font-weight: 700; margin: 10px 4px 4px; }
  .wiki-nav-item { text-align: left; background: rgba(0,0,0,0.28); border: 1px solid rgba(255,255,255,0.08); border-radius: 7px; padding: 8px 10px; cursor: pointer; color: var(--text); transition: border-color .15s, background .15s; overflow-wrap: anywhere; }
  .wiki-nav-item:hover { border-color: var(--accent); background: rgba(93,173,226,0.12); }
  .wiki-nav-item.active { border-color: var(--accent); background: rgba(93,173,226,0.2); }
  .wiki-nav-item .wn-t { font-size: 0.85rem; font-weight: 600; display: block; }
  .wiki-nav-item .wn-s { font-size: 0.72rem; color: var(--muted); display: block; margin-top: 2px; line-height: 1.3; }
  .wiki-md { font-size: 0.89rem; line-height: 1.6; color: var(--text); overflow-wrap: anywhere; max-width: 100%; }
  .wiki-md h1, .wiki-md h2, .wiki-md h3, .wiki-md h4 { color: #fff; margin: 18px 0 8px; line-height: 1.3; }
  .wiki-md h1 { font-size: 1.4rem; border-bottom: 1px solid var(--border); padding-bottom: 6px; margin-top: 4px; }
  .wiki-md h2 { font-size: 1.15rem; border-bottom: 1px solid rgba(255,255,255,0.1); padding-bottom: 4px; color: var(--accent); }
  .wiki-md h3 { font-size: 1rem; color: #cde6fa; }
  .wiki-md p { margin: 8px 0; }
  .wiki-md ul, .wiki-md ol { margin: 8px 0; padding-left: 22px; }
  .wiki-md li { margin: 4px 0; }
  .wiki-md code { background: rgba(0,0,0,0.45); border: 1px solid rgba(255,255,255,0.12); padding: 1px 5px; border-radius: 4px; font-family: monospace; font-size: 0.83em; color: #9cdcfe; overflow-wrap: anywhere; }
  .wiki-md pre { background: rgba(0,0,0,0.55); border: 1px solid var(--border); border-radius: 7px; padding: 10px 12px; overflow-x: auto; margin: 10px 0; }
  .wiki-md pre code { background: transparent; border: 0; padding: 0; color: #e6edf3; font-size: 0.81rem; }
  .wiki-md table { width: 100%; border-collapse: collapse; margin: 10px 0; font-size: 0.83rem; }
  .wiki-md .tbl-wrap { overflow-x: auto; max-width: 100%; margin: 10px 0; border-radius: 7px; }
  .wiki-md .tbl-wrap table { margin: 0; }
  .wiki-md img { max-width: 100%; height: auto; border-radius: 6px; }
  .wiki-md th, .wiki-md td { border: 1px solid rgba(255,255,255,0.14); padding: 6px 9px; text-align: left; }
  .wiki-md th { background: rgba(93,173,226,0.15); color: #fff; font-weight: 600; }
  .wiki-md blockquote { margin: 10px 0; padding: 8px 12px; border-left: 3px solid var(--accent); background: rgba(93,173,226,0.09); border-radius: 0 6px 6px 0; color: #d6e4f0; }
  .wiki-md a { color: var(--accent); text-decoration: none; }
  .wiki-md a:hover { text-decoration: underline; }
  .wiki-md hr { border: 0; border-top: 1px solid var(--border); margin: 14px 0; }
  .about-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 12px; }
  .about-card { display: flex; align-items: center; gap: 12px; background: rgba(0,0,0,0.34); border: 1px solid var(--border); border-radius: 9px; padding: 12px 14px; text-decoration: none; color: var(--text); transition: border-color .15s, transform .15s, background .15s; }
  .about-card:hover { border-color: var(--accent); background: rgba(93,173,226,0.14); transform: translateY(-2px); }
  .about-card img { width: 34px; height: 34px; object-fit: contain; flex-shrink: 0; border-radius: 6px; }
  .about-card .ac-title { font-weight: 700; font-size: 0.92rem; color: #fff; display: block; }
  .about-card .ac-sub { font-size: 0.76rem; color: var(--muted); display: block; margin-top: 2px; }
  .site-footer { max-width: 1400px; margin: 14px auto 24px; padding: 14px 22px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; border-top: 1px solid rgba(255,255,255,0.1); color: var(--muted); font-size: 0.8rem; }
  .footer-icons { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .footer-icons a { display: inline-flex; align-items: center; justify-content: center; width: 34px; height: 34px; border-radius: 8px; background: rgba(0,0,0,0.32); border: 1px solid rgba(255,255,255,0.1); transition: border-color .15s, transform .15s, background .15s; }
  .footer-icons a:hover { border-color: var(--accent); background: rgba(93,173,226,0.18); transform: translateY(-2px); }
  .footer-icons img { width: 22px; height: 22px; object-fit: contain; }
  .toast-stack { position: fixed; right: 18px; bottom: 18px; z-index: 90; display: flex; flex-direction: column; gap: 8px; max-width: 360px; pointer-events: none; }
  .toast { pointer-events: auto; background: rgba(0,22,42,0.95); border: 1px solid var(--border); border-left: 4px solid var(--accent); color: var(--text); border-radius: 8px; padding: 10px 14px; font-size: 0.84rem; box-shadow: 0 10px 26px rgba(0,0,0,0.55); display: flex; align-items: center; gap: 8px; animation: fadeIn .15s ease-out; }
  .toast.success { border-left-color: var(--green); }
  .toast.warn { border-left-color: #f5b041; }
  .toast.error { border-left-color: var(--red); }
  .toast.ai { border-left-color: #bb8fce; }
  @keyframes fadeIn { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: translateY(0); } }
  @keyframes ptvSpin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
  @keyframes ptvDots { 0%, 20% { content: ''; } 40% { content: '.'; } 60% { content: '..'; } 80%, 100% { content: '...'; } }
  .busy-dots::after { display: inline-block; width: 1.2em; text-align: left; content: '...'; animation: ptvDots 1.2s steps(1, end) infinite; }
  .btn-busy { position: relative; opacity: 0.82; cursor: progress !important; }
  .btn-busy::before { content: ''; display: inline-block; width: 11px; height: 11px; margin-right: 6px; border: 2px solid currentColor; border-top-color: transparent; border-radius: 50%; vertical-align: -1px; animation: ptvSpin 0.8s linear infinite; }
  #busy { position: fixed; inset: 0; z-index: 9999; background: rgba(3, 21, 38, 0.35); backdrop-filter: blur(3px); -webkit-backdrop-filter: blur(3px); display: flex; flex-direction: column; align-items: center; justify-content: center; transition: opacity .2s ease-out; }
  #busy.hidden { opacity: 0; pointer-events: none; }
  #busy img { width: 72px; height: 72px; animation: ptvSpin 1.1s linear infinite; filter: drop-shadow(0 4px 12px rgba(0, 0, 0, 0.65)); }
  #busy p { margin-top: 14px; font-weight: 700; letter-spacing: 1.2px; color: var(--accent); font-size: 0.9rem; text-shadow: 0 2px 8px rgba(0, 0, 0, 0.85); }
  #busy small { margin-top: 6px; color: var(--muted); font-size: 0.76rem; text-shadow: 0 1px 6px rgba(0, 0, 0, 0.85); }

  /* Tablet layout (<= 1024px) */
  @media (max-width: 1024px) {
    header, .tabs, main { padding-left: 14px; padding-right: 14px; }
    .tabs { position: sticky; top: 0; background: rgba(3,21,38,0.88); backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px); padding-top: 6px; z-index: 30; scrollbar-width: none; }
    .tabs::-webkit-scrollbar { display: none; }
    .tab, .inst-tab { min-height: 40px; display: inline-flex; align-items: center; }
    .shell { padding: 16px; border-radius: 0 12px 12px 12px; }
    .stats { grid-template-columns: repeat(2, 1fr); }
    .grid3, .grid4 { grid-template-columns: repeat(2, 1fr); }
    .epg-ch, .epg-corner { width: 145px; }
    .epg-outer { height: 62vh; min-height: 360px; }
    .modal-box { width: 94vw; max-width: 94vw; max-height: 92vh; padding: 16px; }
    button, input, select { min-height: 40px; }
  }

  /* Mobile layout (<= 680px) */
  @media (max-width: 680px) {
    .banner { padding: 10px 10px 4px; }
    .banner img { max-height: 40px; }
    header { padding: 6px 10px 10px; }
    .tabs { padding: 6px 10px 0; gap: 5px; -webkit-overflow-scrolling: touch; }
    .tab { padding: 9px 13px; font-size: 0.74rem; border-radius: 9px 9px 0 0; }
    main { padding: 0 10px calc(36px + env(safe-area-inset-bottom, 0px)); }
    .shell { padding: 12px; border-radius: 0 10px 10px 10px; }
    .stats { grid-template-columns: 1fr 1fr; gap: 8px; }
    .stat-card { padding: 9px 11px; }
    .grid2, .grid3, .grid4 { grid-template-columns: 1fr; }
    #searchBox { min-width: 0 !important; width: 100%; }
    #pane-channels .toolbar button { flex: 1 1 calc(50% - 4px); margin-left: 0 !important; }
    #pane-channels table, #pane-channels tbody { display: block; width: 100%; background: transparent; border: 0; }
    #pane-channels thead { display: none; }
    #pane-channels tbody tr {
      display: flex; flex-direction: column; gap: 7px; padding: 13px; margin-bottom: 10px;
      background: linear-gradient(155deg, rgba(8,36,64,0.68), rgba(0,18,36,0.62));
      border: 1px solid var(--border); border-left: 3px solid var(--accent); border-radius: 12px;
      box-shadow: 0 6px 16px rgba(0,0,0,0.28);
    }
    #pane-channels tbody td { display: block; width: 100%; padding: 0; border: 0; background: transparent !important; }
    #pane-channels tbody td:first-child { font-size: 0.78rem; color: var(--accent); font-weight: 700; }
    #pane-channels tbody td:first-child::before { content: "CH "; font-weight: 700; }
    #pane-channels tbody td:last-child { margin-top: 4px; }
    #pane-channels tbody td:last-child .ch-actions { display: flex; gap: 8px; }
    #pane-channels tbody td:last-child button { flex: 1; }
    .pane table { display: block; overflow-x: auto; -webkit-overflow-scrolling: touch; }
    .epg-ch, .epg-corner { width: 112px; font-size: 0.75rem; padding: 6px; }
    .epg-channel-name { width: 112px; padding: 0 6px; }
    .epg-channel-name img { width: 24px; height: 18px; }
    .time-slot { width: 130px; }
    .epg-outer { height: 58vh; min-height: 320px; }
    .cal-cell { min-height: 54px; padding: 4px; }
    .cal-name { font-size: 0.68rem; }
    .cal-kw { display: none; }
    .modal { padding: 8px; align-items: flex-end; }
    .modal-box { width: 100%; max-width: 100%; max-height: 92vh; padding: 16px 14px calc(16px + env(safe-area-inset-bottom, 0px)); border-radius: 16px 16px 10px 10px; }
    .toast-stack { left: 10px; right: 10px; bottom: calc(12px + env(safe-area-inset-bottom, 0px)); max-width: none; }
    input, select, textarea { font-size: 16px; min-height: 42px; }
    button { min-height: 42px; }
    .path-tag .tag-txt { max-width: 180px; }
  }
  .welcome-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(195px, 1fr)); gap: 10px; margin: 12px 0; }
  .welcome-step { background: rgba(0,14,28,0.45); border: 1px solid rgba(93,173,226,0.32); border-radius: 8px; padding: 11px 12px; }
  .welcome-step .ws-num { display: inline-flex; align-items: center; justify-content: center; width: 22px; height: 22px; border-radius: 50%; background: var(--accent); color: #001829; font-weight: 800; font-size: 0.78rem; margin-right: 6px; }
  .welcome-step h4 { margin: 0 0 6px; font-size: 0.9rem; color: #fff; display: flex; align-items: center; }
  .welcome-step p { margin: 0; font-size: 0.81rem; color: var(--muted); line-height: 1.42; }
  .welcome-tips { background: rgba(93,173,226,0.1); border: 1px solid rgba(93,173,226,0.3); border-radius: 8px; padding: 10px 12px; margin: 10px 0 14px; font-size: 0.82rem; line-height: 1.48; color: rgba(255,255,255,0.9); }
  .welcome-tips ul { margin: 5px 0 0 18px; padding: 0; }
  .welcome-tips li { margin-bottom: 4px; }
  .tour-highlight { position: relative; z-index: 94 !important; outline: 2px solid var(--accent) !important; box-shadow: 0 0 0 5px rgba(93,173,226,0.35), 0 8px 24px rgba(0,0,0,0.6) !important; border-radius: 6px; }
  .tour-tip { position: fixed; z-index: 95; width: min(340px, calc(100vw - 24px)); background: linear-gradient(180deg, #003b66 0%, #00203a 100%); border: 1px solid var(--accent); border-radius: 10px; padding: 13px 15px; box-shadow: 0 18px 44px rgba(0,0,0,0.75); display: none; }
  .tour-tip.open { display: block; }
  .tour-tip-hd { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 6px; }
  .tour-tip-hd b { color: var(--accent); font-size: 0.92rem; }
  .tour-tip-step { font-size: 0.72rem; color: var(--muted); font-weight: 600; }
  .tour-tip-body { font-size: 0.83rem; line-height: 1.45; color: var(--text); margin-bottom: 11px; }
  .tour-tip-ft { display: flex; justify-content: space-between; align-items: center; gap: 6px; }
</style>
<link id="customThemeLink" rel="stylesheet" href="/custom.css" />
</head>
<body>
<div id="busy"><img src="/media/spinner.png" alt="Loading..." /><p class="busy-dots">WORKING</p><small id="busySub">Working in the background...</small></div>
<div class="banner"><img src="/media/splashtext.png" alt="PseudoTV Live" onerror="retryImg(this,'',true)" /></div>
<header>
  <h1>Channel Studio <span class="pill">Manager</span></h1>
  <div class="toolbar" style="margin:0">
    <button type="button" class="sec" onclick="openWelcomeModal()" title="Open the first-time Welcome Guide and interactive UI tour">Quick Tour</button>
    <button id="rebuildAllBtn" class="sec" onclick="rebuildAll()" title="Re-scan sources and rebuild M3U/XMLTV guide schedules for all enabled channels">Rebuild Guide</button>
  </div>
</header>

<div class="tabs">
  <div class="tab active" data-tab="channels" onclick="switchTab('channels', this)">Channels</div>
  <div class="tab" data-tab="guide" onclick="switchTab('guide', this)">Live EPG Guide</div>
  <div class="tab" data-tab="dvr" onclick="switchTab('dvr', this)">DVR &amp; Timers</div>
  <div class="tab" data-tab="seasonal" onclick="switchTab('seasonal', this)">Seasonal Calendar</div>
  <div class="tab" data-tab="multiroom" onclick="switchTab('multiroom', this)">Multiroom Proxy</div>
  <div class="tab" data-tab="backup" onclick="switchTab('backup', this)">Backup &amp; System</div>
  <div class="tab" data-tab="wiki" onclick="switchTab('wiki', this)">Help &amp; About</div>
</div>

<main>
  <div class="shell">
  <div class="inst-tabs" id="instanceTabs"></div>
  <div id="activePeerBanner" class="badge" style="display:none;margin-bottom:10px;padding:5px 10px;border-color:var(--accent);color:var(--accent)"></div>
  <div id="offlinePeerBanner" class="warn-banner" style="border-color:var(--red);background:rgba(231,76,60,0.16);color:#fadbd8"></div>
  <div id="draftRestoreBanner" class="warn-banner" style="display:none;border-color:var(--accent);background:rgba(93,173,226,0.14);color:var(--text);flex-direction:column;align-items:stretch;gap:8px"></div>
  <div class="stats" id="stats"></div>
  <div id="cacheWarnBanner" class="warn-banner"></div>

  <!-- CHANNELS TAB -->
  <section id="pane-channels" class="pane active">
    <div class="toolbar">
      <input id="searchBox" placeholder="Filter channels by name, group, or #..." oninput="scheduleRenderChannels()" style="min-width:260px" title="Filter channels by channel number, name, or group" />
      <button class="blue" onclick="openEditor()" title="Create a new custom channel from library paths, playlists, plugins, or streams">+ New Channel</button>
      <button class="blue" onclick="openSmartPicks()" title="Build channels with AI, Smart Picks, Trakt &amp; MDBList lists">+ Smart Picks</button>
      <div class="ms-drop" id="chHealthDrop" style="display:none">
        <button type="button" id="chHealthBadge" class="pill" onclick="toggleMsMenu('chHealthMenu', event)" style="border-color:#f39c12;color:#f8c471;background:rgba(243,156,18,0.14);cursor:pointer;padding:4px 10px" title="Click or hover to inspect channels needing attention"></button>
        <div class="ms-menu" id="chHealthMenu" onclick="event.stopPropagation()" style="min-width:300px;max-width:420px;left:0;right:auto"></div>
      </div>
      <button class="sec" onclick="runAutotune()" style="margin-left:auto" title="Auto-scan your Kodi library to add missing genre, network, studio, show, playlist &amp; seasonal channels (keeps existing channels, rebuilds guide)">Autotune</button>
      <button class="danger" onclick="clearAllChannels()" title="Delete all channels to start clean">Delete All</button>
    </div>
    <div id="chBulkBar" class="toolbar" style="display:none;margin-bottom:8px;padding:7px 10px;border:1px solid var(--accent);border-radius:6px;background:rgba(93,173,226,0.12);gap:6px;flex-wrap:wrap">
      <span id="chBulkCount" class="pill">0 selected</span>
      <button type="button" class="sec" onclick="bulkToggleEnabled(true)" title="Enable all checked channels in your lineup and EPG">Enable</button>
      <button type="button" class="sec" onclick="bulkToggleEnabled(false)" title="Disable all checked channels without deleting their configuration">Disable</button>
      <select id="bulkPresetSelect" style="min-width:130px" title="Choose a saved rule &amp; overlay preset (e.g. Late Night CRT, Kids Safe) to apply to all checked channels"><option value="default">Default Preset</option></select>
      <button type="button" class="sec" onclick="bulkApplyPreset()" title="Apply the selected preset's rules and overlays to all checked channels">Apply Preset</button>
      <button type="button" class="sec" onclick="bulkRebuildChannels()" title="Force-rebuild the EPG guide for all checked channels">Rebuild</button>
      <button type="button" class="danger" onclick="bulkDeleteChannels()" title="Permanently delete all checked channels from your lineup">Delete Selected</button>
      <button type="button" class="sec" onclick="clearChannelSelection()" style="margin-left:auto" title="Uncheck all selected channels">Clear</button>
    </div>
    <table>
      <thead><tr><th style="width:32px"><input type="checkbox" id="chSelectAll" onchange="toggleSelectAllChannels(this.checked)" title="Select all visible channels" /></th><th>#</th><th>Channel</th><th>Groups</th><th>Rules &amp; Sources</th><th>Now Playing</th><th>Actions</th></tr></thead>
      <tbody id="chBody"></tbody>
    </table>
  </section>

  <!-- GUIDE TAB -->
  <section id="pane-guide" class="pane">
    <div class="toolbar">
      <select id="guideGroupFilter" onchange="renderGuideGrid()" style="min-width:160px" title="Filter the guide by channel group"><option value="">All Groups</option></select>
      <input id="guideSearch" placeholder="Filter guide channels or shows..." oninput="renderGuideGrid()" style="min-width:220px" title="Search channels or programme titles in the guide" />
      <select id="guideViewMode" onchange="setGuideViewMode(this.value)" style="min-width:155px" title="Switch EPG layout"><option value="cards">View: Compact Cards</option><option value="timeline">View: TV Timeline</option></select>
      <button class="sec" onclick="loadGuide()" title="Reload live guide schedule from the proxy">Refresh Guide</button>
      <span style="color:var(--muted);font-size:0.82rem">Click any show to Record DVR or Schedule Timer.</span>
    </div>
    <div class="epg-legend">
      <span class="epg-leg-chip"><i class="epg-leg-dot" style="background:#1d4e89"></i>Movie / Drama</span>
      <span class="epg-leg-chip"><i class="epg-leg-dot" style="background:#5b2c6f"></i>Show / Comedy</span>
      <span class="epg-leg-chip"><i class="epg-leg-dot" style="background:#1e6b3a"></i>Sports</span>
      <span class="epg-leg-chip"><i class="epg-leg-dot" style="background:#875a12"></i>Kids</span>
      <span class="epg-leg-chip"><i class="epg-leg-dot" style="background:#7b245c"></i>Music</span>
      <span class="epg-leg-chip"><i class="epg-leg-dot" style="background:#3b5343"></i>Doc</span>
      <span class="epg-leg-chip"><i class="epg-leg-dot" style="background:#145a5a"></i>News</span>
      <span class="epg-leg-chip"><i class="epg-leg-dot" style="background:#7b241c"></i>Seasonal</span>
    </div>
    <div id="guideGrid" style="border:1px solid var(--border);border-radius:8px;overflow:hidden"></div>
  </section>

  <!-- DVR & TIMERS TAB -->
  <section id="pane-dvr" class="pane">
    <h3>DVR Recordings <span class="badge">M3U VOD / Recordings</span></h3>
    <table style="margin-bottom:20px">
      <thead><tr><th>Title</th><th>Path</th><th>Resume Seek</th><th>Duration</th><th>Action</th></tr></thead>
      <tbody id="recBody"></tbody>
    </table>
    <h3>Scheduled Watch &amp; Record Timers</h3>
    <table>
      <thead><tr><th>Type</th><th>Channel</th><th>Title</th><th>Airs At</th><th>Action</th></tr></thead>
      <tbody id="tmrBody"></tbody>
    </table>
  </section>

  <!-- MULTIROOM TAB -->
  <section id="pane-multiroom" class="pane">
    <div class="card" style="margin-bottom:16px">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:6px">
        <h3 style="margin:0">Peer Lineup Clone &amp; Automatic Sync</h3>
        <label style="display:flex;align-items:center;gap:8px;cursor:pointer;font-size:0.86rem;font-weight:600">
          <input type="checkbox" id="mrPeerLineupSyncChk" onchange="togglePeerLineupSync(this.checked)" />
          <span>Allow Peer Lineup Sync / Clone</span>
        </label>
      </div>
      <p style="color:var(--muted);font-size:0.84rem;line-height:1.45;margin-top:0">
        When enabled on multiple boxes sharing the same MySQL/MariaDB library, channel edits automatically sync across online peers and catch up on startup — without duplicating channels in Kodi PVR. Boxes with this disabled remain independent <strong>Outliers</strong>.
      </p>
      <div class="toolbar">
        <button class="blue" type="button" onclick="cloneLineupToPeers()" title="Push your complete channel lineup and rules to all online opted-in LAN peers">Clone My Lineup &rarr; All Online Peers</button>
        <span id="peerCloneStatus" style="font-size:0.82rem;color:var(--muted)"></span>
      </div>
    </div>
    <div class="card" style="margin-bottom:16px">
      <h3 style="margin-top:0">LAN Peers &amp; Multiroom Client Mode</h3>
      <div class="toolbar">
        <input id="peerUrlInput" placeholder="http://192.168.0.51:50001" style="min-width:260px" title="Base URL of the primary PseudoTV Live box on your LAN (e.g. http://192.168.0.51:50001)" />
        <button class="blue" onclick="linkPeer()" title="Follow the primary server's M3U/XMLTV and live SSE guide updates">Link Direct to Remote Server</button>
        <button class="sec" onclick="unlinkPeer()" title="Switch this box back to standalone local mode">Use Local Standalone</button>
      </div>
      <div id="peerList"></div>
    </div>
    <details class="card">
      <summary style="cursor:pointer;font-weight:700;font-size:0.95rem">Direct Proxy URLs (IPTV Simple &amp; Multiroom Clients)</summary>
      <p style="color:var(--muted);font-size:0.84rem;margin-top:10px">Point any LAN Kodi / IPTV Simple client directly at these URLs to stream M3U, XMLTV, and Genre Colors straight from this server's RAM:</p>
      <div class="field"><label>M3U Playlist URL</label><div class="codebox" id="urlM3u"></div></div>
      <div class="field"><label>XMLTV EPG URL</label><div class="codebox" id="urlXml"></div></div>
      <div class="field"><label>DVB Genres XML URL</label><div class="codebox" id="urlGen"></div></div>
    </details>
  </section>

  <!-- SEASONAL CALENDAR TAB -->
  <section id="pane-seasonal" class="pane">
    <div class="toolbar" style="justify-content:space-between">
      <div class="toolbar" style="margin:0">
        <button class="sec" onclick="stepSeasonMonth(-1)" title="Previous month">◀ Prev</button>
        <b id="seasonMonthLabel" style="font-size:1.05rem;min-width:150px;text-align:center;color:var(--accent)"></b>
        <button class="sec" onclick="stepSeasonMonth(1)" title="Next month">Next ▶</button>
      </div>
      <div class="toolbar" style="margin:0;gap:6px">
        <button class="sec" type="button" onclick="exportSeasonalPack()" title="Download your custom seasonal events as a shareable .json pack">Export Pack</button>
        <label class="sec" style="display:inline-flex;align-items:center;padding:6px 11px;border-radius:6px;border:1px solid var(--border);background:rgba(255,255,255,0.08);cursor:pointer;font-size:0.84rem" title="Import a .json seasonal preset pack and sync to LAN peers">
          Import Pack<input type="file" accept=".json,application/json" style="display:none" onchange="importSeasonalPack(this)" />
        </label>
        <button class="blue" onclick="openSeasonEditor()" title="Create a custom holiday or themed seasonal channel date">+ Add Custom Season</button>
      </div>
    </div>
    <div id="seasonMonthGrid" class="cal-grid" style="margin-bottom:14px"></div>
    <div id="seasonEditBox" class="card" style="display:none">
      <h3 id="seTitle" style="margin-top:0">Edit Seasonal Entry</h3>
      <div class="grid2">
        <div class="field"><label title="Calendar date key: MM-DD repeats every year, or YYYY-MM-DD for a single year.">Date Key (MM-DD recurring or YYYY-MM-DD)</label><input id="seKey" placeholder="12-25 or 2026-12-25" /></div>
        <div class="field"><label title="Display name for this seasonal holiday/event channel.">Theme Name</label><input id="seName" placeholder="e.g. Cozy Christmas Eve" /></div>
      </div>
      <div class="grid2">
        <div class="field"><label title="Primary keyword matched against library titles/plots on this date.">Search Keyword</label><input id="seKeyword" placeholder="e.g. Christmas" /></div>
        <div class="field"><label title="Comma-separated genres associated with this seasonal theme.">Genres (comma-separated)</label><input id="seGenres" placeholder="Family, Holiday, Comedy" /></div>
      </div>
      <div class="grid2">
        <div class="field"><label title="Short tagline or EPG description shown for this seasonal theme.">Tagline / EPG Description</label><input id="seTagline" placeholder="Holiday classics all day..." /></div>
        <div class="field">
          <label title="Optional custom logo URL or /logos/... path for this seasonal channel.">Logo URL (optional)</label>
          <div style="display:flex;gap:8px;align-items:center">
            <input id="seLogo" style="flex:1" oninput="updateSeasonLogoPreview(this.value)" placeholder="https://... or /logos/..." />
            <img id="seLogoPreview" class="cal-icon" style="display:none;width:36px;height:36px" alt="" onerror="retryImg(this,'',true)" />
          </div>
        </div>
      </div>
      <div class="card" style="background:rgba(0,0,0,0.22);margin-bottom:10px">
        <label style="font-size:0.75rem;color:var(--accent);text-transform:uppercase;letter-spacing:0.5px;font-weight:700;display:block;margin-bottom:8px">Library Filter Rules (What Plays on This Day)</label>
        <div id="seRuleList" class="tag-list" style="margin-bottom:10px"></div>
        <div class="toolbar" style="margin-bottom:6px">
          <select id="sfMedia" title="Whether this rule matches Movies, TV Episodes, or both">
            <option value="both">Movies &amp; TV</option>
            <option value="movies">Movies Only</option>
            <option value="episodes">TV Episodes Only</option>
          </select>
          <select id="sfField" title="Kodi metadata field to match against">
            <option value="title">Title</option>
            <option value="tvshow">TV Show</option>
            <option value="actor">Actor / Cast</option>
            <option value="director">Director</option>
            <option value="plot">Plot / Description</option>
            <option value="genre">Genre</option>
            <option value="studio">Studio / Network</option>
            <option value="tag">Tag</option>
            <option value="country">Country</option>
            <option value="year">Year</option>
          </select>
          <select id="sfOp" title="Comparison operator for the filter rule">
            <option value="contains">contains</option>
            <option value="is">equals</option>
            <option value="greaterthan">after (&gt;)</option>
            <option value="lessthan">before (&lt;)</option>
          </select>
          <input id="sfVals" placeholder="Keywords (comma-separated, e.g. Christmas, Elf)" style="flex:1;min-width:190px" onkeydown="if(event.key==='Enter'){event.preventDefault();addSeasonFilterRule();}" title="Comma-separated match values for this rule" />
          <select id="sfSort" title="Sort order for matched seasonal items"><option value="random">Sort: Random</option><option value="episode">Sort: Episode</option><option value="year">Sort: Year</option></select>
          <button type="button" class="sec" onclick="addSeasonFilterRule()" title="Add this filter rule to the seasonal entry">+ Add Rule</button>
          <button type="button" class="blue" onclick="testSeasonFilter()" title="Preview which items in your Kodi library match these rules">Test Library Match</button>
        </div>
        <div id="seTestOut" class="codebox" style="display:none;margin-top:8px"></div>
      </div>
      <div class="toolbar" style="justify-content:flex-end;margin:0">
        <button class="danger" id="seDelBtn" onclick="deleteSeasonEntry()" title="Remove custom override for this date">Delete Override</button>
        <button class="sec" onclick="document.getElementById('seasonEditBox').style.display='none'" title="Discard unsaved changes">Cancel</button>
        <button onclick="saveSeasonEntry()" title="Save seasonal entry and push to LAN peers">Save &amp; Sync to Network</button>
      </div>
    </div>
  </section>

  <!-- BACKUP & RAM TAB -->
  <section id="pane-backup" class="pane">
    <div class="inst-tabs" id="sysSubTabs" style="margin-bottom:14px">
      <button type="button" class="inst-tab active" data-sys="backup" onclick="switchSystemSub('backup', this)">Backup &amp; Host</button>
      <button type="button" class="inst-tab" data-sys="settings" onclick="switchSystemSub('settings', this)">Settings</button>
    </div>
    <div id="sys-sub-backup">
    <div class="grid2">
      <div class="card">
        <h3 style="margin-top:0">Channel Backup (Channels &amp; DVR)</h3>
        <div class="toolbar">
          <button class="blue" onclick="window.open('/api/export')" title="Export channels, recordings, and timers to a JSON file">Download Channels JSON</button>
          <input type="file" id="importFile" accept=".json" onchange="importJson(event)" title="Import a previously exported channels JSON backup" />
        </div>
        <h3>Full System Dump (Channels + Custom Seasons + Durations)</h3>
        <div class="toolbar">
          <button onclick="window.open('/api/export/full')" title="Export channels, custom seasonal dates, and cached media durations">Download Full Backup</button>
          <input type="file" id="importFullFile" accept=".json" onchange="importFullJson(event)" title="Restore a full system backup JSON file" />
        </div>
        <div class="toolbar" style="margin-bottom:0">
          <button class="danger" onclick="cleanStartReset()" title="Wipe all channels, DB cache, AI logos, and multiroom link to start fresh">Clean Start (Reset Channels &amp; PVR)</button>
        </div>
      </div>
      <div class="card">
        <h3 style="margin-top:0">Host &amp; Environment</h3>
        <div id="sysDetails" class="kv-grid" style="margin-bottom:14px"></div>
        <h3 style="margin-top:0">Store &amp; Cache Breakdown</h3>
        <div id="ramBar" class="ram-bar"></div>
        <div id="ramLegend" class="epg-legend" style="margin-bottom:10px"></div>
        <div id="ramDetails" class="kv-grid"></div>
      </div>
    </div>
    </div>

    <div id="sys-sub-settings" style="display:none">
    <div class="toolbar" style="justify-content:space-between">
      <div style="color:var(--muted);font-size:0.86rem">Configure <strong>Global Defaults</strong> for the selected Kodi instance.</div>
      <div class="toolbar" style="margin:0">
        <button class="sec" onclick="loadSettings()" title="Reload saved settings from Kodi">Reload</button>
        <button id="saveSettingsBtn" onclick="saveSettings()" title="Save all modified settings on this page to Kodi (Ctrl+S)">Save Settings</button>
      </div>
    </div>
    <div style="margin:0 0 12px;padding:9px 12px;border-radius:7px;background:rgba(93,173,226,0.12);border:1px solid rgba(93,173,226,0.35);font-size:0.82rem;line-height:1.4;color:#d6eaf8">
      <strong>Global vs. Per-Channel Rules:</strong> Settings on this page are <em>global defaults</em> applied to all channels. Any rule configured per-channel in <strong>Channels → Edit</strong> always overrides the matching global setting here.
    </div>
    <div class="inst-tabs" id="settingsSubTabs" style="margin-bottom:14px">
      <button type="button" class="inst-tab active" data-sub="general" onclick="switchSettingsSub('general', this)">General</button>
      <button type="button" class="inst-tab" data-sub="playback" onclick="switchSettingsSub('playback', this)">Playback &amp; Overlays</button>
      <button type="button" class="inst-tab" data-sub="fillers" onclick="switchSettingsSub('fillers', this)">Fillers &amp; Media</button>
      <button type="button" class="inst-tab" data-sub="multiroom" onclick="switchSettingsSub('multiroom', this)">Multiroom</button>
      <button type="button" class="inst-tab" data-sub="ai" onclick="switchSettingsSub('ai', this)">AI &amp; Integrations</button>
      <button type="button" class="inst-tab" data-sub="diag" onclick="switchSettingsSub('diag', this)">Diagnostics</button>
    </div>

    <div id="set-sub-general" class="set-sub">
      <div class="grid2">
        <div class="card">
          <h3 style="margin-top:0">General &amp; Guide</h3>
          <div class="field"><label title="Display name for this Kodi box in Multiroom discovery and the top instance switcher.">Friendly Instance Name</label><input id="set_Remote_NAME" placeholder="KSG-Desktop" /></div>
          <div class="field"><label title="Custom folder path where PseudoTV Live stores exports, logos, and user data (e.g. special://userdata/addon_data/plugin.video.pseudotv.live or smb://NAS/PseudoTV).">User Folder</label><input id="set_User_Folder" placeholder="special://userdata/addon_data/..." title="Custom folder path for exports, logos, and user data (e.g. smb://NAS/PseudoTV)" /></div>
          <div class="field">
            <label title="Dropdown checkbox picker of installed Kodi logo resource packs (default packs are pre-checked when unset).">Logo Resource Addons</label>
            <div class="ms-drop" id="resDrop_Resource_Logos">
              <button type="button" class="ms-btn" id="resBtn_Resource_Logos" onclick="toggleResourceDrop('Resource_Logos', event)" title="Select installed Kodi image resource packs for channel logos."><span>Select logo resource addons...</span><span>▾</span></button>
              <div class="ms-menu" id="resMenu_Resource_Logos" onclick="event.stopPropagation()"></div>
            </div>
            <input type="hidden" id="set_Resource_Logos" />
          </div>
          <div class="grid2">
            <div class="field"><label title="Minimum number of days of EPG guide kept built ahead (e.g. 3 = always keep 3 days scheduled; per-channel min_days can override).">Min Guide Days</label><input id="set_Min_Days" type="number" min="1" max="14" /><small class="hint">Minimum EPG horizon kept built ahead (overridden by channel <code>min_days</code>).</small></div>
            <div class="field"><label title="Target number of days of EPG guide generated during full builds or top-ups (e.g. 7 = build a full week ahead).">Max Guide Days</label><input id="set_Max_Days" type="number" min="1" max="14" /><small class="hint">Target EPG horizon built during full/top-up runs.</small></div>
          </div>
          <div class="grid2">
            <div class="field"><label title="Chooses whether EPG cells and Next-Up banners prefer wide Landscape/Fanart (16:9) or tall Poster/Clearlogo artwork.">EPG Artwork Style</label><select id="set_EPG_Artwork"><option value="0">Landscape / Fanart</option><option value="1">Poster / Clearlogo</option></select><small class="hint">Preferred image type for EPG cells and Next-Up.</small></div>
            <div class="field"><label title="How many seconds Info/OnNext overlays stay visible before auto-hiding (e.g. 10 = hides after 10 seconds).">OSD / OnNext Timer (s)</label><input id="set_OSD_Timer" type="number" min="5" max="120" /><small class="hint">Seconds before overlay banners auto-hide.</small></div>
          </div>
        </div>
        <div class="card">
          <h3 style="margin-top:0">Behavior &amp; Discovery</h3>
          <div class="toolbar" style="flex-direction:column;align-items:flex-start;gap:7px">
            <label title="Automatically scans your Kodi library on startup/schedules to discover missing predefined channels."><input type="checkbox" id="set_Enable_Autotune" /> Enable Autotune Discovery</label>
            <label title="Exposes channel group tags in M3U so Kodi Live TV shows category filter tabs."><input type="checkbox" id="set_Enable_Grouping" /> Enable EPG Channel Groups</label>
            <label title="Falls back to the nearest upcoming seasonal holiday channel when no holiday is active today."><input type="checkbox" id="set_Nearest_Holiday" /> Nearest Holiday Fallback (Seasonal)</label>
            <label title="Creates local filler folders (bumpers, commercials, trailers, ratings) under User Folder if missing."><input type="checkbox" id="set_Build_Filler_Folders" /> Auto-Create Filler Folders</label>
            <label title="Automatically tells PVR IPTV Simple to reload when channels or guide data change."><input type="checkbox" id="set_Enable_PVR_RELOAD" /> Auto-Reload IPTV Simple on Changes</label>
            <label title="Allows background guide builds and top-ups to run while video or radio is playing."><input type="checkbox" id="set_Run_While_Playing" /> Build Guide While Playing</label>
            <label title="Automatically removes DVR recording entries older than 14 days."><input type="checkbox" id="set_Clean_Recordings" /> Auto-Prune Old Recordings (14d)</label>
          </div>
        </div>
      </div>
      <details class="card" style="margin-top:12px" ontoggle="if(this.open)loadCustomCss()">
        <summary style="cursor:pointer;font-weight:600;color:var(--accent)">Custom Web UI CSS (Optional — <code>custom.css</code>)</summary>
        <p style="color:var(--muted);font-size:0.8rem;margin:8px 0">Override theme colors or styles without changing the default UI. Saved to <code>addon_data/.../custom.css</code>. Example: <code>:root { --accent: #f39c12; --bg-dark: #1a1025; }</code></p>
        <textarea id="customCssText" rows="6" style="width:100%;font-family:monospace;font-size:0.8rem" placeholder=":root {&#10;  --accent: #5dade2;&#10;}"></textarea>
        <div class="toolbar" style="margin:8px 0 0">
          <button type="button" onclick="saveCustomCss()">Save &amp; Apply CSS</button>
          <button type="button" class="sec" onclick="resetCustomCss()">Reset to Default</button>
        </div>
      </details>
    </div>

    <div id="set-sub-playback" class="set-sub" style="display:none">
      <div class="grid2">
        <div class="card">
          <h3 style="margin-top:0">Playback &amp; Seek</h3>
          <div class="grid2">
            <div class="field"><label title="How Kodi launches tuned channels: PVR / Live keeps PVR OSD + live seek; Playlist queues a continuous channel playlist; VOD plays the current programme from 0:00.">Playback Method</label><select id="set_Playback_Method"><option value="0">PVR / Live (Default)</option><option value="1">Playlist (Continuous)</option><option value="2">VOD (From 0:00)</option></select><small class="hint">PVR / Live (live seek, default), Playlist (continuous queue), or VOD (from 0:00).</small></div>
            <div class="field"><label title="Auto-stop PseudoTV playback after Kodi has been idle (no remote/input) for this long, with a 15-second 'Are You Still Watching?' prompt.">Idle Timer (Sleep)</label><select id="set_Idle_Timer"><option value="0">Off</option><option value="1">3 Hours</option><option value="2">6 Hours</option><option value="3">12 Hours</option><option value="4">24 Hours</option></select><small class="hint">Shows a 15s prompt before stopping unattended playback (0 = Off).</small></div>
          </div>
          <div class="grid2">
            <div class="field"><label title="Minimum live offset (seconds) before PseudoTV seeks into a programme instead of starting at 0:00 (e.g. 30 = if <30s into a show, start from the beginning).">Seek Tolerance (s)</label><input id="set_Seek_Tolerance" type="number" min="0" max="600" /><small class="hint">Minimum offset before seeking into a live slot.</small></div>
            <div class="field"><label title="If a live programme is already past this % complete, tune directly to the next programme instead (e.g. 85 = skip credits if >=85% done).">Seek Threshold (%)</label><input id="set_Seek_Threshold" type="number" min="50" max="100" /><small class="hint">Skip to next show if live slot is past this %.</small></div>
          </div>
          <div class="toolbar" style="flex-direction:column;align-items:flex-start;gap:7px">
            <label title="Automatically starts the next scheduled show when the current one ends so channels run continuously."><input type="checkbox" id="set_Enable_Auto_Next" /> Auto-Play Next Programme on Channel End</label>
            <label title="Prevents PseudoTV channel playback from scrobbling to Trakt globally (per-channel disable_trakt can also set this)."><input type="checkbox" id="set_Disable_Trakt" /> Disable Trakt Scrobbling</label>
            <label title="Restores Kodi's previous watched status after PseudoTV finishes playing an item."><input type="checkbox" id="set_Rollback_Watched" /> Rollback Watched Status</label>
          </div>
        </div>
        <div class="card">
          <h3 style="margin-top:0">Overlays &amp; Channel Bug</h3>
          <div class="grid2">
            <div class="field"><label title="Controls the Up-Next notification shown near the end of a show (Off, Info Banner, Popup, or Auto-Play).">OnNext Mode</label><select id="set_OnNext_Mode"><option value="0">Off</option><option value="1">Info Banner</option><option value="2">Popup</option><option value="3">Play</option></select><small class="hint">Global Up-Next prompt (overridden by channel <code>show_onnext</code>).</small></div>
            <div class="field"><label title="Shows a non-blocking corner Restart overlay with auto-countdown to continue live if you tune in past this completion % (e.g. 15 = asks to restart if >15% in).">Replay Prompt (%)</label><input id="set_Replay_Percentage" type="number" min="0" max="100" /><small class="hint">Corner Restart overlay if past this %; auto-continues live after OSD Timer (overridden by <code>restart_percentage</code>).</small></div>
          </div>
          <div class="grid2">
            <div class="field"><label title="Screen coordinates in 1920x1080 pixels (Auto or X,Y — e.g. Auto or 1320,860) for the OnNext prompt.">OnNext Position (XY)</label><input id="set_OnNext_Position_XY" placeholder="Auto" title="Auto or X,Y in 1920x1080 coordinates (e.g. 1320,860)" /></div>
            <div class="field"><label title="Screen coordinates in 1920x1080 pixels (Auto or X,Y — e.g. Auto or 1720,900) for the corner channel bug.">Channel Bug Position (XY)</label><input id="set_Channel_Bug_Position_XY" placeholder="Auto" title="Auto or X,Y in 1920x1080 coordinates (e.g. 1720,900)" /></div>
          </div>
          <div class="grid2">
            <div class="field"><label title="Opacity/fade percentage for the corner channel bug logo (e.g. 0 = solid opaque, 50 = semi-transparent, 95 = nearly invisible).">Channel Bug Transparency (%)</label><input id="set_ChannelBug_Transparency" type="number" min="0" max="95" /></div>
            <div class="field">
              <label title="8-digit hex tint color (AARRGGBB) applied to the corner channel bug when Force Diffuse Color is enabled (e.g. FFFFFFFF = white, FF5DADE2 = blue, 80FFFFFF = 50% alpha white).">Channel Bug Color (Hex AARRGGBB)</label>
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                <input type="color" id="bugColorPicker" value="#ffffff" oninput="syncBugHexFromPicker(this.value)" title="Pick color" style="width:42px;height:34px;padding:2px;border-radius:6px;cursor:pointer;flex-shrink:0" />
                <input id="set_ChannelBug_Color" placeholder="FFFFFFFF" maxlength="8" oninput="syncBugPickerFromHex()" style="flex:1;min-width:110px;font-family:monospace;text-transform:uppercase" />
                <div style="display:flex;gap:4px;align-items:center" title="Quick color palette">
                  <button type="button" onclick="syncBugHexFromPicker('#FFFFFF')" style="width:20px;height:20px;padding:0;border-radius:4px;border:1px solid rgba(255,255,255,0.4);background:#FFFFFF" title="White (FFFFFF)"></button>
                  <button type="button" onclick="syncBugHexFromPicker('#5DADE2')" style="width:20px;height:20px;padding:0;border-radius:4px;border:1px solid rgba(255,255,255,0.4);background:#5DADE2" title="PseudoTV Blue"></button>
                  <button type="button" onclick="syncBugHexFromPicker('#F5B041')" style="width:20px;height:20px;padding:0;border-radius:4px;border:1px solid rgba(255,255,255,0.4);background:#F5B041" title="Amber"></button>
                  <button type="button" onclick="syncBugHexFromPicker('#58D68D')" style="width:20px;height:20px;padding:0;border-radius:4px;border:1px solid rgba(255,255,255,0.4);background:#58D68D" title="Green"></button>
                  <button type="button" onclick="syncBugHexFromPicker('#EC7063')" style="width:20px;height:20px;padding:0;border-radius:4px;border:1px solid rgba(255,255,255,0.4);background:#EC7063" title="Coral Red"></button>
                  <button type="button" onclick="syncBugHexFromPicker('#BB8FCE')" style="width:20px;height:20px;padding:0;border-radius:4px;border:1px solid rgba(255,255,255,0.4);background:#BB8FCE" title="Purple"></button>
                  <button type="button" onclick="syncBugHexFromPicker('#D0D3D4')" style="width:20px;height:20px;padding:0;border-radius:4px;border:1px solid rgba(255,255,255,0.4);background:#D0D3D4" title="Silver"></button>
                </div>
              </div>
            </div>
          </div>
          <div class="toolbar" style="flex-direction:column;align-items:flex-start;gap:7px">
            <label title="Master switch for PseudoTV's custom playback overlays (channel bug, vignettes, CRT bezels, info banners). Includes automatic anti-burn-in pixel shifting every 45s (±16px)."><input type="checkbox" id="set_Overlay_Enable" /> Enable Channel Overlays <small class="hint" style="display:block;margin-left:20px">Includes automatic anti-burn-in pixel shifting every 45s (±16px) on channel bugs, vignettes, and CRT bezels.</small></label>
            <label title="Displays the channel's corner watermark/logo during playback."><input type="checkbox" id="set_Enable_ChannelBug" /> Show Channel Bug Logo</label>
            <label title="Tints the channel bug logo with the chosen Channel Bug Color hex value."><input type="checkbox" id="set_Force_Diffuse" /> Force Channel Bug Diffuse Color</label>
            <label title="Briefly shows the programme info banner whenever you tune to a channel."><input type="checkbox" id="set_Enable_OnInfo" /> Show Info Overlay on Tune</label>
            <label title="Uses EDL sidecar files (when present) to automatically skip TV show intros."><input type="checkbox" id="set_Enable_Skip_Intro" /> Auto-Skip Intro (EDL Sidecars)</label>
          </div>
          <div class="field" style="margin-top:8px">
            <label title="Select installed Kodi image resource packs used for Screen Vignette / CRT overlays (supports _Day / _Night pairs).">Overlay Resource Packs</label>
            <div class="ms-drop" id="resDrop_Resource_Overlays">
              <button type="button" class="ms-btn" id="resBtn_Resource_Overlays" onclick="toggleResourceDrop('Resource_Overlays', event)" title="Select installed Kodi image resource packs for screen overlays."><span>Select overlay resource addons...</span><span>▾</span></button>
              <div class="ms-menu" id="resMenu_Resource_Overlays" onclick="event.stopPropagation()"></div>
            </div>
            <input type="hidden" id="set_Resource_Overlays" />
          </div>
          <div class="field" style="margin-top:8px">
            <label title="Optional global overlay applied to all channels that do not specify their own Overlay Effect.">Default Overlay Effect (All Channels)</label>
            <select id="set_Default_Overlay" onchange="toggleCustomOverlayInputs();updateDefaultOverlayPreview()" title="Default overlay applied across all channels unless overridden per channel.">
              <option value="">Off</option>
            </select>
            <div id="set_Default_Overlay_CustomWrap" style="display:none;margin-top:6px;gap:6px;align-items:center">
              <input id="set_Default_Overlay_Custom" oninput="updateDefaultOverlayPreview(true)" placeholder="Path or URL to custom overlay (.png, .jpg, .gif, .webp, .bmp, .tga, .tif)..." style="flex:1" />
              <input type="file" id="set_Default_Overlay_File" accept=".png,.jpg,.jpeg,.gif,.webp,.bmp,.tga,.tif,.tiff" style="display:none" onchange="uploadCustomOverlayImage(this, 'set_Default_Overlay_Custom', () => updateDefaultOverlayPreview(true))" />
              <button type="button" class="sec" onclick="document.getElementById('set_Default_Overlay_File').click()">Choose Image...</button>
            </div>
            <div id="set_Default_Overlay_Preview" class="vig-preview off"><span class="vig-label">Off (Clean Video)</span></div>
          </div>
          <div class="field" style="margin-top:8px">
            <label title="Background shown behind the video window and overlay when no video is playing (including between shows).">Idle / Between-Video Background</label>
            <select id="set_Overlay_Idle_BG" onchange="toggleCustomOverlayInputs();updateDefaultOverlayPreview(true)" title="Background shown behind the overlay when no video is playing.">
              <option value="black">Black (Default)</option>
              <option value="static">TV Static</option>
              <option value="green">Digital Green</option>
              <option value="custom">Custom Image...</option>
            </select>
            <div id="set_Overlay_Idle_BG_CustomWrap" style="display:none;margin-top:6px;gap:6px;align-items:center">
              <input id="set_Overlay_Idle_BG_Custom" placeholder="Path or URL to custom idle BG (.png, .jpg, .gif, .webp, .bmp, .tga, .tif)..." style="flex:1" />
              <input type="file" id="set_Overlay_Idle_BG_File" accept=".png,.jpg,.jpeg,.gif,.webp,.bmp,.tga,.tif,.tiff" style="display:none" onchange="uploadCustomOverlayImage(this, 'set_Overlay_Idle_BG_Custom')" />
              <button type="button" class="sec" onclick="document.getElementById('set_Overlay_Idle_BG_File').click()">Choose Image...</button>
            </div>
            <small class="hint">Shown behind the foreground overlay only when no video is playing (including between content changes).</small>
          </div>
          <div class="field" style="margin-top:8px">
            <label title="Dims CRT bezels, vignettes, and overlays (30-100%) to reduce static pixel wear on OLED/plasma displays.">Overlay Brightness (%)</label>
            <input id="set_Overlay_Brightness" type="number" min="30" max="100" step="5" />
            <small class="hint">Lower (e.g. 65-80%) on OLED TVs to reduce static bezel burn-in risk; 100% = full brightness.</small>
          </div>
        </div>
      </div>
    </div>

    <div id="set-sub-fillers" class="set-sub" style="display:none">
      <div class="grid2">
        <div class="card">
          <h3 style="margin-top:0">Media &amp; Durations</h3>
          <div class="grid2">
            <div class="field"><label title="Maximum number of items fetched per channel build (e.g. 250 = up to 250 items; chunked in 50-item batches on low-RAM SoCs).">Page Limit</label><input id="set_Page_Limit" type="number" min="25" max="1000" /><small class="hint">Max items fetched per channel build (50-item chunks on SoC).</small></div>
            <div class="field"><label title="Uses fast Kodi library runtimes or probes actual media file headers when runtimes are missing.">Duration Source</label><select id="set_Duration_Type"><option value="0">Kodi Metadata (Fast)</option><option value="1">Parse Actual Runtime / Headers</option></select><small class="hint">How item runtimes are resolved during channel builds.</small></div>
          </div>
          <div class="field"><label title="Where parsed media durations are saved: fast local SQLite DB, Kodi's library metadata, or both.">Duration Storage Target</label><select id="set_Store_Duration_Mode"><option value="0">Local Database (Fast)</option><option value="1">Kodi Library Metadata (Low-Priority Queue)</option><option value="2">Both (Local DB + Kodi Library)</option></select></div>
          <div class="field"><label title="Where black-bar-verified video aspect ratios are saved when Verify Video Aspect via Capture is enabled.">Aspect Ratio Storage Target</label><select id="set_Store_Aspect_Mode"><option value="0">Local Database (Fast)</option><option value="1">Kodi Library Metadata (Low-Priority Queue)</option><option value="2">Both (Local DB + Kodi Library)</option></select><small class="hint">Where capture-verified video aspect ratios are saved.</small></div>
          <div class="field"><label title="Path to an exported Netscape cookies.txt file used for YouTube trailer/stream playback.">YouTube Cookies File</label><input id="set_Youtube_Cookies" placeholder="Path to cookies.txt" /></div>
          <div class="field">
            <label title="View, paste, or save your youtube.com cookies.txt contents directly from the browser.">YouTube Cookies Contents (Netscape cookies.txt — Copy / Paste)</label>
            <textarea id="ytCookieContent" rows="3" style="width:100%;font-family:monospace;font-size:0.78rem" placeholder="# Netscape HTTP Cookie File — paste exported youtube.com cookies.txt here"></textarea>
            <div class="toolbar" style="margin:6px 0 0;justify-content:flex-end">
              <button type="button" class="sec" onclick="loadYoutubeCookies()">Reload</button>
              <button type="button" class="sec" onclick="copyYoutubeCookies()">Copy</button>
              <button type="button" class="sec" onclick="pasteYoutubeCookies()">Paste</button>
              <button type="button" class="blue" onclick="saveYoutubeCookies()">Save Cookie File</button>
            </div>
          </div>
          <div class="toolbar" style="flex-direction:column;align-items:flex-start;gap:7px">
            <label title="Saves resolved item durations in PseudoTV's database so future builds skip re-probing."><input type="checkbox" id="set_Store_Duration" /> Cache Parsed Durations in Database</label>
            <label title="Captures active video frames via Kodi during CRT/vignette playback to detect black bars, refit the video window, and save the true aspect ratio."><input type="checkbox" id="set_Verify_Aspect_Ratio" /> Verify Video Aspect via Capture (Black-Bar Fit)</label>
            <label title="Global default for ignoring bonus features/extras (checked = ignore; per-channel rules can override)."><input type="checkbox" id="set_Enable_Extras" /> Ignore Extras <small class="hint">(Global default; channel <code>include_extras</code>/<code>exclude_extras</code> overrides)</small></label>
            <label title="Global default for ignoring Season 0 (S00) specials (checked = ignore; per-channel rules can override)."><input type="checkbox" id="set_Ignore_Specials" /> Ignore Specials (S00) <small class="hint">(Global default; channel <code>include_specials</code>/<code>exclude_specials</code> overrides)</small></label>
            <label title="Global default for ignoring .strm internet/plugin shortcut files (checked = ignore; per-channel rules can override)."><input type="checkbox" id="set_Enable_Strms" /> Ignore .strm Files <small class="hint">(Global default; channel <code>include_strms</code>/<code>exclude_strm</code> overrides)</small></label>
            <label title="Global default for ignoring 3D video files (checked = ignore; per-channel rules can override)."><input type="checkbox" id="set_Enable_3D" /> Ignore 3D Media <small class="hint">(Global default; channel <code>include_3d</code>/<code>exclude_3d</code> overrides)</small></label>
          </div>
        </div>
        <div class="card">
          <h3 style="margin-top:0">Interleave &amp; Fillers <small class="hint" style="font-weight:400">(Global Defaults)</small></h3>
          <div class="grid2">
            <div class="field"><label title="Default number of consecutive episodes/items per show or path before alternating to the next (0 = Off, leaves default/XSP order as-is). Example: 1 = A, B, A, B; 2 = A, A, B, B.">Interleave Count</label><input id="set_Interleave_Set" type="number" min="0" max="25" /><small class="hint">0 = Off (preserve default/XSP order); <code>1</code> = 1-by-1, <code>2</code> = 2-by-2 when interleaving.</small></div>
            <div class="field"><label title="When set above 1, automatically enables Even Shows Interleave on multi-show channels with order=default (e.g. 2 = 2 episodes per show before rotating; 0 = off).">Even Distribution</label><input id="set_Enable_Even" type="number" min="0" max="10" /><small class="hint">&gt;1 auto-enables interleave on channels with <code>order=default</code>.</small></div>
          </div>
          <div class="grid2">
            <div class="field"><label title="Global pre-roll filler level before programmes (e.g. 0 = Off, 1 = Enabled using Pre-Roll Chance, 2+ = higher frequency).">Pre-Roll Mode</label><input id="set_Enable_Preroll" type="number" min="0" max="5" /><small class="hint">0 = Off, 1+ = enabled before shows (overridden by channel <code>filler_mode</code>).</small></div>
            <div class="field"><label title="Percentage chance (0–100) of inserting a bumper/rating pre-roll clip before a show (e.g. 50 = roughly half the time).">Pre-Roll Chance (%)</label><input id="set_Random_Pre_Chance" type="number" min="0" max="100" /><small class="hint">Probability of inserting pre-roll clips.</small></div>
          </div>
          <div class="grid2">
            <div class="field"><label title="Global post-roll filler level after programmes and inside TV Grid Padding gaps (e.g. 0 = Off, 1 = Enabled).">Post-Roll Mode</label><input id="set_Enable_Postroll" type="number" min="0" max="5" /><small class="hint">0 = Off, 1+ = commercials/trailers after shows &amp; in grid gaps.</small></div>
            <div class="field"><label title="Percentage chance (0–100) of inserting a commercial/trailer post-roll clip after a show (e.g. 50 = roughly half the time).">Post-Roll Chance (%)</label><input id="set_Random_Post_Chance" type="number" min="0" max="100" /><small class="hint">Probability of inserting post-roll clips.</small></div>
          </div>
          <div class="grid2">
            <div class="field"><label title="Minimum show runtime (minutes) required before EDL mid-roll commercial breaks are inserted (e.g. 45 = only on shows 45+ minutes long).">Mid-Roll Min Duration (min)</label><input id="set_Midroll_Min_Minutes" type="number" min="5" max="240" /><small class="hint">Min runtime before EDL mid-rolls fire (channel <code>commercial_break_min</code> overrides).</small></div>
            <div class="field" style="display:flex;align-items:flex-end;padding-bottom:8px"><label title="Inserts mid-roll filler breaks at EDL scene/commercial markers on long programmes."><input type="checkbox" id="set_Enable_Midroll" /> Insert EDL Mid-Roll Breaks</label></div>
          </div>
          <div class="toolbar" style="flex-direction:column;align-items:flex-start;gap:7px">
            <label title="Master switch allowing bumpers, ratings, commercials, and trailers to play between shows and in grid gaps."><input type="checkbox" id="set_Enable_Fillers" /> Enable Fillers (Bumpers, Trailers, Adverts)</label>
            <label title="Allows trailers from your Kodi movie library (local or YouTube) to be used as trailer fillers."><input type="checkbox" id="set_Include_Trailers_KODI" /> Include Kodi Movie Trailers (YouTube &amp; Local)</label>
            <label title="Forces interleaved shows to keep strict episode sequence across rotations."><input type="checkbox" id="set_Enable_Even_Force_Episode" /> Even Distribution: Force Episode Mode</label>
            <label title="Shuffles the source order when using Even Distribution interleave."><input type="checkbox" id="set_Enable_Even_Force_Random" /> Even Distribution: Force Random Order</label>
          </div>
          <details class="lib-grp" style="margin-top:8px;border:1px solid var(--border);border-radius:6px;padding:4px 8px;background:rgba(0,0,0,0.2)">
            <summary><span>Filler Resource Addons</span><span class="cnt">optional</span></summary>
            <div class="field" style="margin-top:6px">
              <label title="Kodi resource addons providing channel bumpers.">Bumpers Resource Addons</label>
              <div class="ms-drop" id="resDrop_Resource_Bumpers">
                <button type="button" class="ms-btn" id="resBtn_Resource_Bumpers" onclick="toggleResourceDrop('Resource_Bumpers', event)"><span>Select bumper resource addons...</span><span>▾</span></button>
                <div class="ms-menu" id="resMenu_Resource_Bumpers" onclick="event.stopPropagation()"></div>
              </div>
              <input type="hidden" id="set_Resource_Bumpers" />
            </div>
            <div class="field">
              <label title="Kodi resource addons providing MPAA/TV rating cards.">Ratings Resource Addons</label>
              <div class="ms-drop" id="resDrop_Resource_Ratings">
                <button type="button" class="ms-btn" id="resBtn_Resource_Ratings" onclick="toggleResourceDrop('Resource_Ratings', event)"><span>Select rating resource addons...</span><span>▾</span></button>
                <div class="ms-menu" id="resMenu_Resource_Ratings" onclick="event.stopPropagation()"></div>
              </div>
              <input type="hidden" id="set_Resource_Ratings" />
            </div>
            <div class="field">
              <label title="Kodi resource addons providing commercial/advert clips.">Adverts Resource Addons</label>
              <div class="ms-drop" id="resDrop_Resource_Adverts">
                <button type="button" class="ms-btn" id="resBtn_Resource_Adverts" onclick="toggleResourceDrop('Resource_Adverts', event)"><span>Select advert resource addons...</span><span>▾</span></button>
                <div class="ms-menu" id="resMenu_Resource_Adverts" onclick="event.stopPropagation()"></div>
              </div>
              <input type="hidden" id="set_Resource_Adverts" />
            </div>
            <div class="field">
              <label title="Kodi resource addons providing movie trailers.">Trailers Resource Addons</label>
              <div class="ms-drop" id="resDrop_Resource_Trailers">
                <button type="button" class="ms-btn" id="resBtn_Resource_Trailers" onclick="toggleResourceDrop('Resource_Trailers', event)"><span>Select trailer resource addons...</span><span>▾</span></button>
                <div class="ms-menu" id="resMenu_Resource_Trailers" onclick="event.stopPropagation()"></div>
              </div>
              <input type="hidden" id="set_Resource_Trailers" />
            </div>
          </details>
          <div class="card" style="margin-top:14px;background:rgba(0,0,0,0.2)">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px">
              <h4 style="margin:0;color:var(--accent)">Custom Shared Filler Lists (Playable Kodi Paths &amp; URLs)</h4>
              <div class="toolbar" style="margin:0;gap:6px">
                <button type="button" class="sec" onclick="exportCustomFillers(false)" title="Export the selected filler category as a shareable .json list">Export Category</button>
                <button type="button" class="sec" onclick="exportCustomFillers(true)" title="Export all custom filler categories as a single .json pack">Export All</button>
                <label class="sec" style="display:inline-flex;align-items:center;padding:5px 10px;border-radius:6px;border:1px solid var(--border);background:rgba(255,255,255,0.08);cursor:pointer;font-size:0.82rem" title="Import a .json filler list or pack (only special:// and non-local URLs are accepted)">
                  Import Pack<input type="file" accept=".json,application/json" style="display:none" onchange="importCustomFillers(this)" />
                </label>
              </div>
            </div>
            <p style="margin:0 0 8px;color:var(--muted);font-size:0.78rem">Curate &amp; share filler clips per category. Only Kodi-playable non-local paths (<code>special://</code>, <code>https://</code>, <code>plugin://</code>, <code>smb://</code>, <code>nfs://</code>) are allowed.</p>
            <div class="toolbar" style="gap:6px;margin-bottom:8px">
              <select id="cfCat" onchange="renderCustomFillersList()" title="Select filler category to curate">
                <option value="bumper">Bumpers</option>
                <option value="rating">Ratings</option>
                <option value="commercial">Commercials</option>
                <option value="trailer">Trailers</option>
                <option value="preroll">Pre-Roll</option>
                <option value="postroll">Post-Roll</option>
              </select>
              <input id="cfTitle" placeholder="Title (e.g. Retro Bumper)" style="min-width:140px;flex:1" />
              <input id="cfPath" placeholder="https://... or special://... or smb://..." style="min-width:210px;flex:2" />
              <input id="cfDur" type="number" min="1" value="30" style="width:72px" title="Duration in seconds" />
              <input id="cfTags" placeholder="Tags (comma-sep)" style="min-width:110px;flex:1" />
              <button type="button" class="blue" onclick="addCustomFillerItem()">+ Add</button>
            </div>
            <div id="cfList" style="max-height:170px;overflow-y:auto;display:flex;flex-direction:column;gap:5px"></div>
          </div>
        </div>
      </div>
    </div>

    <div id="set-sub-multiroom" class="set-sub" style="display:none">
      <div class="card" style="max-width:620px">
        <h3 style="margin-top:0">Multiroom &amp; HTTP Proxy</h3>
        <div class="field"><label title="TCP port used by PseudoTV Live's HTTP proxy and Web Studio (default 50001). Requires Kodi restart.">HTTP Proxy Port (Restart Required)</label><input id="set_TCP_PORT" type="number" min="1024" max="65535" /></div>
        <div class="toolbar" style="flex-direction:column;align-items:flex-start;gap:9px">
          <label title="Makes this Kodi box follow a primary PseudoTV Live server on your LAN instead of building channels locally."><input type="checkbox" id="set_Enable_Client" /> Multiroom Client Mode <small class="hint" style="display:block;margin-left:20px">Makes this Kodi box follow a primary PseudoTV Live server on your LAN (uses its channels, EPG, and guide updates instead of building locally). Leave unchecked on your main or standalone box.</small></label>
          <label title="Broadcasts and discovers other PseudoTV Live instances on your LAN (enabled by default)."><input type="checkbox" id="set_Enable_ZeroConf" /> Enable Peer Instances Over Network (LAN Discovery) <small class="hint" style="display:block;margin-left:20px">Enabled by default. Broadcasts and discovers other PseudoTV Live boxes on your local network for the instance switcher bar and EPG/seasonal sharing. Uncheck to disable network peer instances.</small></label>
          <label title="Opt-in to share and receive cloned channel lineups with other enabled LAN peers. Boxes with this unchecked remain independent outliers with their own lineup."><input type="checkbox" id="set_Enable_Peer_Lineup_Sync" /> Allow Peer Lineup Sync / Clone (Opt-In Shared Lineup) <small class="hint" style="display:block;margin-left:20px">Each participating Kodi box must enable this setting to send or accept cloned channel lineups. Boxes with this unchecked act as independent outliers and keep their own local channels.</small></label>
        </div>
        <div class="field" style="margin-top:8px">
          <label title="Checked LAN peers have their channels &amp; EPG merged into your local lineups. Uncheck a peer to exclude it.">Peers Included in Lineups</label>
          <div id="multiroomLocalShareStatus" style="font-size:0.8rem;color:var(--muted);margin-bottom:6px"></div>
          <div id="multiroomPeerList" style="border:1px solid var(--border);border-radius:6px;padding:8px 10px;background:rgba(0,0,0,0.2);display:flex;flex-direction:column;gap:6px">
            <span style="color:var(--muted);font-size:0.82rem">Scanning for LAN peers...</span>
          </div>
          <input type="hidden" id="set_Disabled_Peers" />
          <small class="hint">Checked peers are merged into your M3U/XMLTV lineups (requires shared MySQL DB &amp; network paths).</small>
        </div>
        <div class="field"><label title="Optional external/remote M3U playlist URL to merge or follow (e.g. http://192.168.1.50:50001/pseudotv.m3u).">Remote M3U URL</label><input id="set_Remote_M3U" placeholder="http://host:port/pseudotv.m3u" /></div>
        <div class="field"><label title="Optional external/remote XMLTV EPG URL to merge or follow (e.g. http://192.168.1.50:50001/pseudotv.xml).">Remote XMLTV URL</label><input id="set_Remote_XMLTV" placeholder="http://host:port/pseudotv.xml" /></div>
        <div class="field"><label title="Optional external/remote genre colors XML URL (e.g. http://192.168.1.50:50001/genres.xml).">Remote Genre URL</label><input id="set_Remote_GENRE" placeholder="http://host:port/genres.xml" /></div>
      </div>
    </div>

    <div id="set-sub-ai" class="set-sub" style="display:none">
      <div class="grid2">
        <div class="card">
          <h3 style="margin-top:0">Trakt &amp; MDBList Integration</h3>
          <p style="margin:0 0 10px;color:var(--muted);font-size:0.84rem"><strong>Public lists</strong> (Trakt public URLs &amp; MDBList <code>/lists/...</code>) work with <strong>no key</strong>. Link Trakt or add an optional MDBList API key for <strong>private / user lists</strong>.</p>
          <div class="toolbar" style="margin:0 0 10px"><button type="button" class="blue trakt-link-btn" onclick="openTraktAuthModal()">Link Trakt (QR / Mobile)</button><span id="traktLinkedBadge" class="badge" style="display:none;color:var(--green);border-color:var(--green)">✓ Trakt Linked</span></div>
          <details class="lib-grp" style="border:1px solid var(--border);border-radius:6px;padding:4px 8px;background:rgba(0,0,0,0.2)">
            <summary><span>Advanced: Trakt &amp; MDBList Keys</span><span class="cnt">optional</span></summary>
            <div class="field" style="margin-top:8px"><label title="Optional Trakt API Client ID (only needed for OAuth device linking or private Trakt lists).">Trakt Client ID (Public/User Lists, Optional)</label><input id="set_Trakt_Client_ID" placeholder="Optional Trakt App Client ID" /></div>
            <div class="field"><label title="Your Trakt username used to fetch your personal and liked lists.">Trakt Username (For Your Lists)</label><input id="set_Trakt_Username" placeholder="Optional Trakt username" /></div>
            <div class="field"><label title="Optional MDBList API key for private or personal MDBList lists (public URLs need no key).">MDBList API Key (Optional — Private / User Lists)</label><input id="set_MDBList_APIKEY" type="password" placeholder="Optional — public MDBList URLs need no key" /><small class="hint">Public MDBList URLs work with no key; add your MDBList key for private/user lists.</small></div>
          </details>
        </div>
        <div class="card">
          <h3 style="margin-top:0">OpenRouter AI</h3>
          <div class="toolbar" style="flex-direction:column;align-items:flex-start;gap:7px">
            <label title="Uses OpenRouter AI (when key is set) to design smart channel specs matched against your Kodi library."><input type="checkbox" id="set_Allow_Artificial_Intelligence" onchange="toggleOpenRouterField()" /> Enable OpenRouter AI Channel Builder</label>
            <div id="openRouterKeyWrap" class="field" style="display:none;width:100%;margin:4px 0 4px 22px">
              <label title="Your OpenRouter API key. Leave blank to keep existing key or use the free local library builder.">OpenRouter API Key (Optional — blank keeps existing / uses free local builder)</label>
              <input id="set_Open_Router_APIKEY" type="password" placeholder="sk-or-v1-..." />
            </div>
            <label title="Generates custom AI channel logos/artwork when no matching logo is found in resource packs."><input type="checkbox" id="set_Enable_Generative_Artwork" /> Enable AI Artwork Fallback</label>
          </div>
          <div class="field"><label title="OpenRouter text model ID used for AI channel building (e.g. openrouter/free).">Contextual AI Model</label><input id="set_Generative_Contextual_Model" placeholder="openrouter/free" /></div>
          <div class="grid2">
            <div class="field"><label title="OpenRouter image model ID used when generating fallback channel logos.">Image Model</label><input id="set_Generative_Image_Model" /></div>
            <div class="field"><label title="Prompt template for AI artwork. Supports {name}, {genre}, {groups}, {order}, {theme}, {type}, {rating}, {art_type}.">Image Style</label><input id="set_Generative_Image_Style" placeholder="modern broadcast TV — optional: {name}, {genre}, {order}, {theme}" /><small class="hint">Supports placeholders: <code>{name}</code>, <code>{genre}</code>, <code>{groups}</code>, <code>{order}</code>, <code>{theme}</code>, <code>{type}</code>, <code>{rating}</code>, <code>{art_type}</code>.</small></div>
          </div>
        </div>
      </div>
    </div>

    <div id="set-sub-diag" class="set-sub" style="display:none">
      <div class="grid2">
        <div class="card">
          <h3 style="margin-top:0">Diagnostics &amp; Cache</h3>
          <div class="toolbar" style="flex-direction:column;align-items:flex-start;gap:9px">
            <label title="Logs detailed channel builds, JSON-RPC calls, and playback traces (turn off when done to save log space)."><input type="checkbox" id="set_Debug_Enable" /> Enable Debug Logging <small class="hint" style="display:block;margin-left:20px">Logs detailed channel builds, JSON-RPC calls, and playback traces (turn off when done to save log space).</small></label>
            <label title="Bypasses short-term RPC cache during channel builds so newly added media appears immediately."><input type="checkbox" id="set_Disable_Cache" /> Disable Library Query Cache <small class="hint" style="display:block;margin-left:20px">Bypasses short-term RPC cache during channel builds. Useful if newly added media isn't appearing yet.</small></label>
            <label title="Writes static M3U/XMLTV copies to disk for external tools alongside the live HTTP proxy."><input type="checkbox" id="set_Enable_File_Export" /> Enable Static File Export <small class="hint" style="display:block;margin-left:20px">Writes static M3U/XMLTV copies to disk for external tools alongside the live HTTP proxy.</small></label>
          </div>
        </div>
        <div class="card">
          <h3 style="margin-top:0">Troubleshooting Guide</h3>
          <ul style="margin:0;padding-left:18px;font-size:0.82rem;line-height:1.55;color:var(--muted)">
            <li><b style="color:var(--text)">Missing EPG / empty guide:</b> Click <b>Rebuild Guide</b> in the header, then check <b>Errors &amp; Warnings</b> below for <code>iptvsimple</code> or XMLTV issues.</li>
            <li><b style="color:var(--text)">Playback or radio fails to start:</b> Enable <b>Debug Logging</b>, save settings, reproduce the issue, then inspect <b>PseudoTV Activity</b> or <b>PseudoTV Lines (kodi.log)</b>.</li>
            <li><b style="color:var(--text)">New media not showing up:</b> Temporarily check <b>Disable Library Query Cache</b> and run <b>Rebuild Guide</b>.</li>
            <li><b style="color:var(--text)">Multiroom box offline:</b> Confirm both boxes share the same subnet, port <code>50001</code> is reachable, and click <b>Scan Peers</b>.</li>
          </ul>
        </div>
      </div>
      <div class="card" style="margin-top:12px">
        <div class="toolbar" style="justify-content:space-between;margin-bottom:8px;flex-wrap:wrap;gap:8px">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <h3 style="margin:0">Dead-Path Health (Pruned Missing Media)</h3>
            <span id="diagDeadPathsCount" class="pill">0</span>
          </div>
          <div class="toolbar" style="margin:0;flex-wrap:wrap;gap:6px">
            <button type="button" class="sec" onclick="loadDiagDeadPaths()">Refresh</button>
            <button type="button" class="sec" onclick="clearDiagDeadPaths()">Clear Dead Paths</button>
            <button type="button" class="sec" onclick="triggerKodiLibraryClean('music')">Clean Music Library</button>
            <button type="button" class="sec" onclick="triggerKodiLibraryClean('video')">Clean Video Library</button>
          </div>
        </div>
        <pre id="diagDeadPathsOut" style="margin:0;padding:10px;border-radius:6px;background:rgba(0,0,0,0.42);border:1px solid var(--border);max-height:180px;overflow:auto;font-size:0.75rem;line-height:1.4;white-space:pre-wrap;word-break:break-word;color:#d6eaf8">No dead media paths (movies, episodes, or tracks) currently flagged.</pre>
      </div>
      <div class="card" style="margin-top:12px">
        <div class="toolbar" style="justify-content:space-between;margin-bottom:8px">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            <h3 style="margin:0">Live Logs</h3>
            <select id="diagLogMode" onchange="loadDiagLogs()" style="min-width:210px">
              <option value="addon">PseudoTV Activity (In-Memory)</option>
              <option value="errors">Errors &amp; Warnings (kodi.log)</option>
              <option value="pseudotv">PseudoTV &amp; IPTV Simple (kodi.log)</option>
              <option value="all">Recent kodi.log Tail</option>
            </select>
          </div>
          <div class="toolbar" style="margin:0">
            <button type="button" class="sec" onclick="loadDiagLogs()">Refresh Logs</button>
            <button type="button" class="sec" onclick="copyDiagLogs()">Copy Logs</button>
          </div>
        </div>
        <div id="diagLogMeta" style="font-size:0.78rem;color:var(--muted);margin-bottom:6px"></div>
        <pre id="diagLogOut" style="margin:0;padding:10px;border-radius:6px;background:rgba(0,0,0,0.42);border:1px solid var(--border);max-height:320px;overflow:auto;font-size:0.76rem;line-height:1.45;white-space:pre-wrap;word-break:break-word;color:#d6eaf8">Select Diagnostics to load recent logs...</pre>
      </div>
    </div>
    </div>
  </section>

  <!-- HELP, WIKI & ABOUT TAB -->
  <section id="pane-wiki" class="pane">
    <div class="inst-tabs" id="helpSubTabs" style="margin-bottom:14px">
      <button type="button" class="inst-tab active" data-sub="docs" onclick="switchHelpSub('docs', this)">Wiki &amp; Docs</button>
      <button type="button" class="inst-tab" data-sub="about" onclick="switchHelpSub('about', this)">About &amp; Community</button>
    </div>

    <div id="help-sub-docs" class="help-sub">
      <div class="card" style="margin-bottom:14px">
        <div class="toolbar" style="justify-content:space-between;margin:0;flex-wrap:wrap;gap:10px">
          <div style="display:flex;align-items:center;gap:10px;flex:1;min-width:240px">
            <input id="wikiSearch" placeholder="Search wiki pages (rules, settings, EPG, catchup, multiroom)..." oninput="filterWikiList()" style="flex:1;max-width:420px" />
          </div>
          <div class="toolbar" style="margin:0;gap:8px;flex-wrap:wrap">
            <a id="wikiForumLink" href="https://forum.kodi.tv/showthread.php?tid=355549" target="_blank" rel="noopener" style="display:inline-block;background:var(--accent);color:#001a2d;padding:7px 13px;border-radius:6px;font-weight:700;text-decoration:none;font-size:0.83rem">Kodi Forum Support &rarr;</a>
            <a id="wikiGithubLink" href="https://github.com/PseudoTV/PseudoTV_Live/wiki" target="_blank" rel="noopener" style="display:inline-block;background:rgba(255,255,255,0.08);border:1px solid var(--border);color:var(--text);padding:7px 13px;border-radius:6px;font-weight:600;text-decoration:none;font-size:0.83rem">GitHub Wiki &rarr;</a>
            <a id="wikiRepoLink" href="https://github.com/PseudoTV/PseudoTV_Live" target="_blank" rel="noopener" style="display:inline-block;background:rgba(255,255,255,0.08);border:1px solid var(--border);color:var(--text);padding:7px 13px;border-radius:6px;font-weight:600;text-decoration:none;font-size:0.83rem">GitHub Repo &rarr;</a>
          </div>
        </div>
      </div>
      <div class="wiki-layout">
        <div class="card" style="padding:12px">
          <div style="font-size:0.75rem;text-transform:uppercase;letter-spacing:0.6px;color:var(--muted);margin-bottom:8px;font-weight:700">Documentation Pages</div>
          <div id="wikiNav" class="wiki-nav"><span style="color:var(--muted);font-size:0.84rem">Loading wiki...</span></div>
        </div>
        <div class="card" style="min-height:420px">
          <div class="toolbar" style="justify-content:space-between;margin:0 0 12px;padding-bottom:10px;border-bottom:1px solid var(--border)">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
              <span id="wikiPageTitle" style="font-size:1.1rem;font-weight:700;color:#fff">Wiki</span>
              <span id="wikiPageCat" class="badge"></span>
            </div>
            <a id="wikiPageExtLink" href="https://github.com/PseudoTV/PseudoTV_Live/wiki" target="_blank" rel="noopener" style="font-size:0.8rem;color:var(--accent);text-decoration:none">View on GitHub &rarr;</a>
          </div>
          <div id="wikiContent" class="wiki-md"><p style="color:var(--muted)">Select a documentation page from the left.</p></div>
        </div>
      </div>
    </div>

    <div id="help-sub-about" class="help-sub" style="display:none">
      <div class="card" style="margin-bottom:14px">
        <div style="display:flex;align-items:center;gap:16px;flex-wrap:wrap;justify-content:space-between">
          <div style="display:flex;align-items:center;gap:14px">
            <img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/pseudotv.png" alt="PseudoTV Live" style="width:52px;height:52px;object-fit:contain;border-radius:10px;background:rgba(0,0,0,0.35);padding:6px;border:1px solid var(--border)" onerror="retryImg(this,'',true)" />
            <div>
              <h2 style="margin:0;color:#fff;font-size:1.25rem">PseudoTV Live <span class="badge" style="vertical-align:middle;margin-left:6px">GPL-3.0</span></h2>
              <div style="color:var(--muted);font-size:0.86rem;margin-top:4px">PseudoTV Live acts like a set-top box for Kodi &mdash; In-Memory Channel Studio, EPG &amp; Multiroom PVR.</div>
            </div>
          </div>
          <div class="toolbar" style="margin:0">
            <a href="https://github.com/PseudoTV/PseudoTV_Live/raw/master/plugin.video.pseudotv.live/changelog.txt" target="_blank" rel="noopener" style="display:inline-block;background:rgba(255,255,255,0.08);border:1px solid var(--border);color:var(--text);padding:7px 13px;border-radius:6px;font-weight:600;text-decoration:none;font-size:0.83rem">Changelog &rarr;</a>
            <button type="button" class="blue" onclick="switchHelpSub('docs')">Open Wiki &amp; Docs</button>
          </div>
        </div>
      </div>
      <div class="card">
        <h3 style="margin-top:0">Community &amp; Official Links</h3>
        <div class="about-grid">
          <a class="about-card" href="https://www.pseudotvlive.com" target="_blank" rel="noopener">
            <img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/pseudotv.png" alt="Website" />
            <div><span class="ac-title">PseudoTVLive.com</span><span class="ac-sub">Official project website</span></div>
          </a>
          <a class="about-card" href="https://github.com/PseudoTV/PseudoTV_Live" target="_blank" rel="noopener">
            <img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/github.png" alt="GitHub" />
            <div><span class="ac-title">GitHub Repository</span><span class="ac-sub">Source code, releases &amp; issues</span></div>
          </a>
          <a class="about-card" href="https://github.com/PseudoTV/PseudoTV_Live/discussions" target="_blank" rel="noopener">
            <img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/github.png" alt="GitHub Discussions" />
            <div><span class="ac-title">GitHub Discussions</span><span class="ac-sub">Feature ideas &amp; Q&amp;A</span></div>
          </a>
          <a class="about-card" href="https://www.youtube.com/@PseudoTVLive" target="_blank" rel="noopener">
            <img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/youtube.png" alt="YouTube" />
            <div><span class="ac-title">YouTube (@PseudoTVLive)</span><span class="ac-sub">Demos, guides &amp; previews</span></div>
          </a>
          <a class="about-card" href="https://bsky.app/profile/pseudotv.com" target="_blank" rel="noopener">
            <img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/bluesky.png" alt="Bluesky" />
            <div><span class="ac-title">Bluesky (@pseudotv.com)</span><span class="ac-sub">Updates &amp; announcements</span></div>
          </a>
          <a class="about-card" href="https://forum.kodi.tv/showthread.php?tid=355549" target="_blank" rel="noopener">
            <img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/kodi.png" alt="Kodi Forum" />
            <div><span class="ac-title">Kodi Support Thread</span><span class="ac-sub">Community support &amp; help</span></div>
          </a>
          <a class="about-card" href="https://www.reddit.com/r/PseudoTV" target="_blank" rel="noopener">
            <img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/reddit.png" alt="Reddit" />
            <div><span class="ac-title">Reddit (r/PseudoTV)</span><span class="ac-sub">Community discussions</span></div>
          </a>
          <a class="about-card" href="https://discord.com/channels/726310663605190662/726310664032878602" target="_blank" rel="noopener">
            <img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/discord.png" alt="Discord" />
            <div><span class="ac-title">Discord</span><span class="ac-sub">Real-time chat &amp; help</span></div>
          </a>
        </div>
      </div>
    </div>
  </section>
  </div>
</main>

<footer class="site-footer">
  <span>PseudoTV Live &mdash; Kodi Set-Top Box &amp; Channel Studio</span>
  <div class="footer-icons">
    <a href="https://www.pseudotvlive.com" target="_blank" rel="noopener" title="PseudoTVLive.com"><img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/pseudotv.png" alt="PseudoTV Live" /></a>
    <a href="https://www.youtube.com/@PseudoTVLive" target="_blank" rel="noopener" title="YouTube (@PseudoTVLive)"><img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/youtube.png" alt="YouTube" /></a>
    <a href="https://github.com/PseudoTV/PseudoTV_Live/discussions" target="_blank" rel="noopener" title="GitHub Discussions"><img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/github.png" alt="GitHub" /></a>
    <a href="https://www.reddit.com/r/PseudoTV" target="_blank" rel="noopener" title="Reddit (r/PseudoTV)"><img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/reddit.png" alt="Reddit" /></a>
    <a href="https://discord.com/channels/726310663605190662/726310664032878602" target="_blank" rel="noopener" title="Discord"><img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/discord.png" alt="Discord" /></a>
    <a href="https://bsky.app/profile/pseudotv.com" target="_blank" rel="noopener" title="Bluesky (@pseudotv.com)"><img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/bluesky.png" alt="Bluesky" /></a>
    <a href="https://forum.kodi.tv/showthread.php?tid=355549" target="_blank" rel="noopener" title="Kodi Forum Support"><img src="https://raw.githubusercontent.com/PseudoTV/PseudoTV_Live/master/wiki/images/kodi.png" alt="Kodi Forum" /></a>
  </div>
</footer>

<!-- CHANNEL EDITOR MODAL -->
<div class="modal-bg" id="editorModal">
  <div class="modal">
    <h2 id="edTitle">Edit Channel</h2>
    <input type="hidden" id="edType" value="library" />
    <div class="ed-sec">
      <div class="ed-sec-hd"><span>Channel Identity &amp; Sources</span><span id="edAutoTypeBadge" class="badge" title="Automatically detected from your selected source paths">Auto: Library</span></div>
      <div style="display:grid;grid-template-columns:86px 1.2fr 1.5fr;gap:8px;align-items:start">
        <div class="field"><label title="Channel number in your EPG guide (1–999, supports decimals like 12.5). Must be unique so channels don't collide.">Ch #</label><input id="edNum" type="number" step="any" min="1" max="999" title="Channel number in your EPG guide (1–999, supports decimals like 12.5)." /></div>
        <div class="field"><label title="Display name shown in Kodi's Live TV guide, channel bug, and OSD.">Channel Name</label><input id="edName" title="Display name shown in Kodi's Live TV guide and OSD." /></div>
        <div class="field">
          <label title="EPG category tabs in Kodi PVR (e.g. Movies, Comedy, Sci-Fi). Pick a group or type any custom group and press Enter or + Add.">Groups</label>
          <input type="hidden" id="edGroups" value="" />
          <div style="display:flex;gap:5px">
            <input id="edGroupInput" list="edGroupOpts" placeholder="Pick or type group..." onkeydown="if(event.key==='Enter'||event.key===','){event.preventDefault();addTagField('groups');}" style="flex:1;min-width:110px" title="Type a custom group name or choose an existing group, then press Enter or + Add" />
            <datalist id="edGroupOpts"></datalist>
            <button type="button" class="sec" style="padding:5px 10px" onclick="addTagField('groups')" title="Add group">+ Add</button>
          </div>
          <div id="edGroupTags" class="tag-list" style="margin-top:4px"></div>
        </div>
      </div>
      <div class="field" style="margin-top:2px;margin-bottom:0">
        <label title="Selected library sources, smart filters, playlists, or plugins for this channel. Pick paths using Library Picker or Smart Picks — source type is detected automatically.">Source Paths (click × to remove)</label>
        <div id="edPathTags" class="tag-list"></div>
        <div id="edSourceWarn" class="epg-det-msg" style="margin-top:6px;background:rgba(245,176,65,0.18);border-color:#f5b041;color:#fdebd0"></div>
        <div style="display:flex;gap:6px;margin-top:6px;flex-wrap:wrap;align-items:center">
          <button type="button" class="blue" onclick="toggleQuickLibPicker()" title="Browse your Kodi shows, genres, studios, networks, decades, folders, and smart playlists">+ Library Picker</button>
          <button type="button" class="sec" onclick="toggleXspBuilder()" title="Build a dynamic Kodi Smart Filter (XSP) using live Kodi library values">+ Dynamic XSP</button>
          <button type="button" class="sec" onclick="openSmartPicks()" title="Browse Smart Picks, Trakt &amp; MDBList lists">+ Smart Picks</button>
        </div>
      </div>
      <div id="xspBuilderWrap" style="display:none;margin:8px 0 0;padding:10px;border:1px solid var(--border);border-radius:8px;background:rgba(0,0,0,0.28)">
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end;margin-bottom:8px">
          <div style="flex:1;min-width:110px"><label style="font-size:0.74rem">Media Type</label><select id="xspType" onchange="onXspTypeChange()"><option value="movies">Movies</option><option value="tvshows">TV Shows</option><option value="episodes">Episodes</option><option value="songs">Music</option></select></div>
          <div style="flex:1;min-width:110px"><label style="font-size:0.74rem">Match</label><select id="xspMatch"><option value="and">All Rules (AND)</option><option value="or">Any Rule (OR)</option></select></div>
          <div style="flex:1;min-width:110px"><label style="font-size:0.74rem">Sort By</label><select id="xspOrderMethod"><option value="random">Random</option><option value="title">Title</option><option value="year">Year</option><option value="rating">Rating</option><option value="dateadded">Date Added</option><option value="episode">Episode</option><option value="playcount">Play Count</option></select></div>
          <div style="flex:1;min-width:100px"><label style="font-size:0.74rem">Direction</label><select id="xspOrderDir"><option value="ascending">Ascending</option><option value="descending">Descending</option></select></div>
          <div style="width:76px"><label style="font-size:0.74rem">Limit</label><input id="xspLimit" type="number" min="0" max="5000" value="0" title="0 = all matching items" /></div>
        </div>
        <div id="xspRuleRows" style="display:flex;flex-direction:column;gap:6px;margin-bottom:8px"></div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
          <button type="button" class="sec" style="padding:4px 9px;font-size:0.76rem" onclick="addXspRuleRow()">+ Add Rule</button>
          <button type="button" class="sec" style="padding:4px 9px;font-size:0.76rem" onclick="buildOrPreviewXsp(true)">Preview Matches</button>
          <button type="button" style="padding:4px 10px;font-size:0.76rem" onclick="buildOrPreviewXsp(false)">+ Add Dynamic XSP to Channel</button>
          <span id="xspPreviewOut" style="font-size:0.76rem;color:var(--muted)"></span>
        </div>
      </div>
      <div id="quickLibWrap" class="field" style="display:none;margin-top:8px;margin-bottom:0">
        <label>Quick Library Source Picker (click group to expand/collapse)</label>
        <input id="edQuickFilter" placeholder="Filter shows, networks, decades, genres, folders, XSP..." oninput="renderQuickLibTree(this.value)" style="margin:4px 0 6px" />
        <div id="edQuickLibTree" class="lib-tree"><span style="color:var(--muted);font-size:0.8rem">Loading library...</span></div>
      </div>
    </div>
    <div class="ed-sec">
      <div class="ed-sec-hd"><span>Playback &amp; Content Rules</span></div>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:8px">
        <div class="field">
          <label title="Universal schedule sort applied across all source types &amp; paths: Random, Episode Order, Even Shows Interleave, Series Marathon, Unwatched First, Recent First, Year, or Duration.">Playback Order</label>
          <select id="edOrder" onchange="toggleOrderBlockField();scheduleRulePreview()" title="Universal sort order applied across all channel sources and paths.">
            <option value="default">Default</option>
            <option value="random">Random</option>
            <option value="interleave">Even Shows Interleave</option>
            <option value="episode">Episode Order</option>
            <option value="series_marathon">Series Marathon</option>
            <option value="unwatched_first">Unwatched First</option>
            <option value="recent_first">Recent First</option>
            <option value="year">Release Year</option>
            <option value="duration">Runtime (Duration)</option>
          </select>
        </div>
        <div class="field">
          <label title="Rounds program end times up to the next 15, 30, or 60-minute TV clock boundary and fills remaining time with bumpers/trailers/adverts.">TV Grid Padding</label>
          <select id="edGrid" onchange="scheduleRulePreview()" title="Rounds program end times up to 15/30/60-min TV clock boundaries.">
            <option value="0">Off</option>
            <option value="15">15 Minutes</option>
            <option value="30">30 Minutes</option>
            <option value="60">60 Minutes</option>
          </select>
        </div>
        <div class="field">
          <label title="Per-channel filler types inserted between shows or into TV Grid Padding gaps (bumper, rating, commercial, trailer).">Fillers</label>
          <div class="ms-drop" id="edFillersDrop">
            <input type="hidden" id="edFillers" value="" />
            <button type="button" class="ms-btn" id="edFillersBtn" onclick="toggleFillersMenu(event)" title="Select one or more filler types (leave empty to use Global Settings)"><span id="edFillersLbl">Global Default</span><span>&#9662;</span></button>
            <div class="ms-menu" id="edFillersMenu" onclick="event.stopPropagation()">
              <label title="Played before programmes (Pre-Roll)."><input type="checkbox" value="bumper" onchange="onFillerCheckChange()" /> Bumpers (Pre-Roll)</label>
              <label title="MPAA/TV rating &amp; audio/video codec cards played before programmes (Pre-Roll)."><input type="checkbox" value="rating" onchange="onFillerCheckChange()" /> Ratings &amp; Codecs (Pre-Roll)</label>
              <label title="Played after programmes, in grid gaps, and at EDL mid-rolls (Post / Mid-Roll)."><input type="checkbox" value="commercial" onchange="onFillerCheckChange()" /> Commercials (Post / Mid-Roll)</label>
              <label title="Movie/show trailers played after programmes and in grid gaps (Post / Mid-Roll)."><input type="checkbox" value="trailer" onchange="onFillerCheckChange()" /> Trailers (Post / Mid-Roll)</label>
            </div>
          </div>
        </div>
        <div class="field"><label title="Minimum number of slots before the same title or show can repeat on this channel (0 = no extra spacing).">Repeat Spacing</label><input id="edSpacing" type="number" min="0" max="20" value="0" oninput="scheduleRulePreview()" /></div>
      </div>
      <div id="edBlockWrap" class="field" style="display:none">
        <label id="edBlockLabel" title="Number of consecutive episodes or items played per show/source before rotating to the next. Example: 2 = 2 from Show A, then 2 from Show B.">Block Size</label>
        <input id="edBlockCount" type="number" min="1" max="20" value="2" oninput="scheduleRulePreview()" />
        <small class="hint">Example: <code>2</code> plays 2 items per show/source before switching; <code>4</code> plays 4 in a row.</small>
      </div>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(108px,1fr));gap:8px">
        <div class="field"><label title="Only include items released in or after this year (e.g. 1990).">Year From</label><input id="edYearMin" type="number" min="0" max="2099" placeholder="1990" oninput="scheduleRulePreview()" /></div>
        <div class="field"><label title="Only include items released in or before this year (e.g. 1999).">Year To</label><input id="edYearMax" type="number" min="0" max="2099" placeholder="1999" oninput="scheduleRulePreview()" /></div>
        <div class="field"><label title="Excludes movies or episodes shorter than this many minutes (0 = no minimum).">Min. Duration</label><input id="edMinDur" type="number" min="0" max="600" value="0" oninput="scheduleRulePreview()" /></div>
        <div class="field"><label title="Excludes movies or episodes longer than this many minutes (0 = no maximum).">Max. Duration</label><input id="edMaxDur" type="number" min="0" max="600" value="0" oninput="scheduleRulePreview()" /></div>
        <div class="field">
          <label title="Excludes items with a Kodi/IMDb review score below this threshold (0–10; Any = no minimum).">Min Score (&#9733;)</label>
          <select id="edRatingMin" onchange="scheduleRulePreview()" title="Excludes items with a Kodi/IMDb review score below this threshold.">
            <option value="">Any</option>
            <option value="5">5.0+</option>
            <option value="6">6.0+</option>
            <option value="6.5">6.5+</option>
            <option value="7">7.0+</option>
            <option value="7.5">7.5+</option>
            <option value="8">8.0+</option>
            <option value="8.5">8.5+</option>
            <option value="9">9.0+</option>
          </select>
        </div>
        <div class="field">
          <label title="Filters out any movie or episode with an MPAA/TV parental rating higher than this.">Max MPAA</label>
          <select id="edRatingMax" onchange="scheduleRulePreview()" title="Excludes items rated higher than this MPAA/TV rating.">
            <option value="">Any</option>
            <option value="G">G / TV-G</option>
            <option value="PG">PG / TV-PG</option>
            <option value="PG-13">PG-13</option>
            <option value="TV-14">TV-14</option>
            <option value="R">R / TV-MA</option>
          </select>
        </div>
      </div>
      <div class="grid2">
        <div class="field">
          <label title="Requires items to have at least one of these genres.">Include Genres</label>
          <div class="ms-drop" id="edIncGenresDrop">
            <input type="hidden" id="edIncGenres" value="" />
            <button type="button" class="ms-btn" id="edIncGenresBtn" onclick="toggleMsMenu('edIncGenresMenu', event)" title="Select genres to include"><span id="edIncGenresLbl">Any</span><span>&#9662;</span></button>
            <div class="ms-menu" id="edIncGenresMenu" onclick="event.stopPropagation()"></div>
          </div>
        </div>
        <div class="field">
          <label title="Excludes items tagged with any of these genres.">Exclude Genres</label>
          <div class="ms-drop" id="edExcGenresDrop">
            <input type="hidden" id="edExcGenres" value="" />
            <button type="button" class="ms-btn" id="edExcGenresBtn" onclick="toggleMsMenu('edExcGenresMenu', event)" title="Select genres to exclude"><span id="edExcGenresLbl">None</span><span>&#9662;</span></button>
            <div class="ms-menu" id="edExcGenresMenu" onclick="event.stopPropagation()"></div>
          </div>
        </div>
      </div>
      <div class="grid2">
        <div class="field">
          <label title="Only includes items whose title, plot, or genres match these keywords.">Include Keywords</label>
          <input type="hidden" id="edKeyword" value="" />
          <div style="display:flex;gap:5px">
            <input id="edKeywordInput" placeholder="e.g. holiday, batman" onkeydown="if(event.key==='Enter'||event.key===','){event.preventDefault();addTagField('kwInc');}" style="flex:1;min-width:90px" />
            <button type="button" class="sec" style="padding:5px 10px" onclick="addTagField('kwInc')" title="Add include keyword">+ Add</button>
          </div>
          <div id="edKeywordTags" class="tag-list" style="margin-top:4px"></div>
        </div>
        <div class="field">
          <label title="Excludes any item whose title, plot, or genres match these keywords.">Exclude Keywords</label>
          <input type="hidden" id="edKwExclude" value="" />
          <div style="display:flex;gap:5px">
            <input id="edKwExcludeInput" placeholder="e.g. trailer, promo" onkeydown="if(event.key==='Enter'||event.key===','){event.preventDefault();addTagField('kwExc');}" style="flex:1;min-width:90px" />
            <button type="button" class="sec" style="padding:5px 10px" onclick="addTagField('kwExc')" title="Add exclude keyword">+ Add</button>
          </div>
          <div id="edKwExcludeTags" class="tag-list" style="margin-top:4px"></div>
        </div>
      </div>
      <div class="toolbar" style="margin-top:4px;gap:6px 14px;font-size:0.82rem">
        <label title="Include this channel in the M3U/XMLTV guide. Uncheck to temporarily hide it without deleting."><input type="checkbox" id="edEnabled" checked /> Enabled</label>
        <label title="Skips movies and episodes already marked watched in Kodi's library."><input type="checkbox" id="edUnwatched" onchange="scheduleRulePreview()" /> Exclude Watched</label>
        <label title="When Year From/To is set, filter TV episodes by each episode's original air date instead of the series premiere year."><input type="checkbox" id="edStrictAiredYear" onchange="scheduleRulePreview()" /> Strict Episode Air Date</label>
        <label title="Allows clicking past/future shows in the EPG to launch as on-demand VOD from the start instead of live-seeking."><input type="checkbox" id="edCatchup" checked /> VOD Catchup</label>
        <label title="Marks this as a Music / Radio channel using dynamic music playlists and Kodi's music visualisation window."><input type="checkbox" id="edRadio" /> Radio</label>
        <label title="Pins this channel to the Favorites group for quick filtering."><input type="checkbox" id="edFav" /> Favorite</label>
      </div>
    </div>
    <details id="edAdvRules" class="lib-grp" style="margin:0 0 10px;border:1px solid rgba(255,255,255,0.12);border-radius:8px;padding:6px 12px;background:rgba(0,14,28,0.34)">
      <summary style="padding:4px 0;justify-content:center;gap:6px"><span>Advanced &amp; Power-User Options</span></summary>
      <div class="ed-sub-hd" style="border-top:none;margin-top:6px;padding-top:0">Visuals, Branding &amp; Access</div>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:8px">
        <div class="field">
          <label title="Applies a retro visual overlay during playback on this channel (CRT scanlines, vignette, or MST3K theater silhouette).">Overlay Effect</label>
          <select id="edVignette" onchange="toggleCustomOverlayInputs();updateVignettePreview()" title="Optional retro video overlay during playback.">
            <option value="">Off</option>
            <option value="scanlines">CRT Scanlines</option>
            <option value="vignette">Screen Vignette</option>
            <option value="mst3k">MST3K Silhouette</option>
            <option value="custom">Custom Image...</option>
          </select>
          <div id="edVignetteCustomWrap" style="display:none;margin-top:6px;gap:6px;align-items:center">
            <input id="edVignetteCustom" oninput="updateVignettePreview(true)" placeholder="Path or URL (.png, .jpg, .gif, .webp, .bmp, .tga, .tif)..." style="flex:1;font-size:0.78rem" />
            <input type="file" id="edVignetteFile" accept=".png,.jpg,.jpeg,.gif,.webp,.bmp,.tga,.tif,.tiff" style="display:none" onchange="uploadCustomOverlayImage(this, 'edVignetteCustom', () => updateVignettePreview(true))" />
            <button type="button" class="sec" style="padding:4px 8px;font-size:0.74rem" onclick="document.getElementById('edVignetteFile').click()">Choose...</button>
          </div>
          <div id="edVignettePreview" class="vig-preview off"><span class="vig-label">Off (Clean Video)</span></div>
          <div style="margin-top:6px;display:flex;align-items:center;gap:6px;flex-wrap:wrap">
            <label for="edOverlayIdleBg" style="font-size:0.72rem;color:var(--muted);margin:0" title="Background shown behind the overlay when no video is playing (including between shows).">Idle BG:</label>
            <select id="edOverlayIdleBg" onchange="toggleCustomOverlayInputs();updateVignettePreview(true)" style="flex:1;min-width:110px;font-size:0.78rem;padding:4px 6px" title="Background behind video window/overlay when no video is playing.">
              <option value="">Global Default</option>
              <option value="black">Black</option>
              <option value="static">TV Static</option>
              <option value="green">Digital Green</option>
              <option value="custom">Custom Image...</option>
            </select>
          </div>
          <div id="edOverlayIdleBgCustomWrap" style="display:none;margin-top:6px;gap:6px;align-items:center">
            <input id="edOverlayIdleBgCustom" oninput="updateVignettePreview(true)" placeholder="Path or URL (.png, .jpg, .gif, .webp, .bmp, .tga, .tif)..." style="flex:1;font-size:0.78rem" />
            <input type="file" id="edOverlayIdleBgFile" accept=".png,.jpg,.jpeg,.gif,.webp,.bmp,.tga,.tif,.tiff" style="display:none" onchange="uploadCustomOverlayImage(this, 'edOverlayIdleBgCustom', () => updateVignettePreview(true))" />
            <button type="button" class="sec" style="padding:4px 8px;font-size:0.74rem" onclick="document.getElementById('edOverlayIdleBgFile').click()">Choose...</button>
          </div>
        </div>
        <div class="field"><label title="Direct image URL or Kodi path for the channel logo (locked override; leave blank to auto-match).">Custom Logo URL</label><input id="edLogo" placeholder="Blank = auto-match" title="Direct image URL or Kodi path for the channel logo (blank = auto-match)." /></div>
        <div class="field"><label title="Optional short prefix label displayed before the channel name in the M3U/guide.">Guide Prefix Label</label><input id="edGuideLabel" placeholder="e.g. [HD]" /></div>
        <div class="field"><label title="Requires a PIN code before tuning to this channel in Kodi.">PIN Lock (4 digits)</label><input id="edPin" maxlength="8" title="Optional PIN required before tuning this channel." /></div>
      </div>
      <div class="ed-sub-hd">Scheduling &amp; Multi-Path</div>
      <div class="grid2">
        <div class="field">
          <label title="How multiple Source Paths are combined: Auto follows Playback Order, Interleave Paths alternates items by your grouping number, Balanced caps each path to equal length, Append plays one path after another.">Multi-Path Mode</label>
          <select id="edPathMode" onchange="togglePathGroupField();scheduleRulePreview()">
            <option value="">Auto (Follow Playback Order)</option>
            <option value="interleave">Interleave Paths (Manual Grouping)</option>
            <option value="balanced">Balanced (Equal Cap + Interleave)</option>
            <option value="append">Append Sequential</option>
          </select>
        </div>
        <div class="field" style="display:flex;align-items:flex-end;padding-bottom:6px"><label title="Loops shorter source paths so they keep repeating alongside longer paths during interleaving."><input type="checkbox" id="edPathRepeat" onchange="scheduleRulePreview()" /> Cycle Shorter Paths</label></div>
      </div>
      <div id="edPathGroupWrap" class="field" style="display:none;margin-bottom:6px">
        <label title="Number of consecutive items taken from each source path before rotating to the next.">Interleave Grouping Number (Items per Path)</label>
        <input id="edPathInterleaveCount" type="number" min="1" max="50" value="1" oninput="scheduleRulePreview()" />
        <small class="hint">Example: <code>1</code> alternates 1-by-1 (A, B, A, B); <code>2</code> groups 2 per path (A, A, B, B).</small>
      </div>
      <div class="grid2">
        <div class="field">
          <label title="Restricts this channel to specific hours of the day. Choose 24/7 for always on.">Active Hours</label>
          <input type="hidden" id="edActiveHours" value="" />
          <div style="display:flex;align-items:center;gap:6px">
            <select id="edStartHour" onchange="syncActiveHours()" style="flex:1" title="Start hour for active broadcast window"></select>
            <span style="color:var(--muted);font-size:0.82rem">to</span>
            <select id="edEndHour" onchange="syncActiveHours()" style="flex:1" title="End hour for active broadcast window"></select>
          </div>
        </div>
        <div class="field">
          <label title="Restricts this channel to specific days of the week (leave all unchecked for every day).">Active Days</label>
          <input type="hidden" id="edDaysOfWeek" value="" />
          <div id="edDaysChecks" class="day-checks">
            <label class="day-chk"><input type="checkbox" value="mon" onchange="syncActiveDays()" /><span>Mon</span></label>
            <label class="day-chk"><input type="checkbox" value="tue" onchange="syncActiveDays()" /><span>Tue</span></label>
            <label class="day-chk"><input type="checkbox" value="wed" onchange="syncActiveDays()" /><span>Wed</span></label>
            <label class="day-chk"><input type="checkbox" value="thu" onchange="syncActiveDays()" /><span>Thu</span></label>
            <label class="day-chk"><input type="checkbox" value="fri" onchange="syncActiveDays()" /><span>Fri</span></label>
            <label class="day-chk"><input type="checkbox" value="sat" onchange="syncActiveDays()" /><span>Sat</span></label>
            <label class="day-chk"><input type="checkbox" value="sun" onchange="syncActiveDays()" /><span>Sun</span></label>
          </div>
        </div>
      </div>
      <div class="ed-sub-hd">Quality, Studios &amp; Overrides</div>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px">
        <div class="field"><label title="Require at least this video resolution (e.g. 1080p excludes SD and 720p).">Min Resolution</label><select id="edMinRes" onchange="scheduleRulePreview()"><option value="">Any</option><option value="sd">SD</option><option value="720p">720p</option><option value="1080p">1080p</option><option value="4k">4K</option></select></div>
        <div class="field"><label title="Cap video resolution at or below this tier (e.g. 1080p excludes 4K streams for older TVs).">Max Resolution</label><select id="edMaxRes" onchange="scheduleRulePreview()"><option value="">Any</option><option value="sd">SD</option><option value="720p">720p</option><option value="1080p">1080p</option><option value="4k">4K</option></select></div>
        <div class="field"><label title="Prioritize family-friendly items during daytime or mature items at night.">Daypart Mode</label><select id="edDaypart" onchange="scheduleRulePreview()"><option value="">Off</option><option value="day_family">Family Daytime (6am–8pm)</option><option value="night_mature">Mature Late Night (9pm–5am)</option></select></div>
        <div class="field"><label title="Caps the maximum number of items scheduled on this channel per build (0 = unlimited).">Max Items Cap</label><input id="edMaxItems" type="number" min="0" max="2000" value="0" oninput="scheduleRulePreview()" /></div>
        <div class="field"><label title="Overrides the global Min Guide Days setting for this channel (0 = use global default).">Min Guide Days</label><input id="edMinDays" type="number" min="0" max="14" value="0" /></div>
        <div class="field"><label title="Max seconds from start of an episode to search for EDL intro skip markers (0 = default 300s).">Skip Intro Max (s)</label><input id="edSkipIntroMax" type="number" min="0" max="900" value="0" /></div>
        <div class="field">
          <label title="Studios or networks to include (leave empty for any).">Include Studios</label>
          <div class="ms-drop" id="edIncStudiosDrop">
            <input type="hidden" id="edIncStudios" value="" />
            <button type="button" class="ms-btn" id="edIncStudiosBtn" onclick="toggleMsMenu('edIncStudiosMenu', event)" title="Select studios or networks to include"><span id="edIncStudiosLbl">Any</span><span>&#9662;</span></button>
            <div class="ms-menu" id="edIncStudiosMenu" onclick="event.stopPropagation()"></div>
          </div>
        </div>
        <div class="field">
          <label title="Studios or networks to exclude.">Exclude Studios</label>
          <div class="ms-drop" id="edExcStudiosDrop">
            <input type="hidden" id="edExcStudios" value="" />
            <button type="button" class="ms-btn" id="edExcStudiosBtn" onclick="toggleMsMenu('edExcStudiosMenu', event)" title="Select studios or networks to exclude"><span id="edExcStudiosLbl">None</span><span>&#9662;</span></button>
            <div class="ms-menu" id="edExcStudiosMenu" onclick="event.stopPropagation()"></div>
          </div>
        </div>
      </div>
      <div class="toolbar" style="margin-top:8px;gap:6px 14px;font-size:0.81rem">
        <label title="Include Specials (S00) on this channel, overriding global Ignore Specials."><input type="checkbox" id="edExclSpecials" onchange="scheduleRulePreview()" /> Include Specials (S00)</label>
        <label title="Include 3D media on this channel, overriding global Ignore 3D Media."><input type="checkbox" id="edExcl3d" onchange="scheduleRulePreview()" /> Include 3D Media</label>
        <label title="Include .strm files on this channel, overriding global Ignore .strm Files."><input type="checkbox" id="edExclStrm" onchange="scheduleRulePreview()" /> Include .strm Files</label>
        <label title="Include Extras/trailers on this channel, overriding global Ignore Extras."><input type="checkbox" id="edExclExtras" onchange="scheduleRulePreview()" /> Include Extras</label>
        <label title="Only include items already marked watched (rewatch / sleep mode)."><input type="checkbox" id="edOnlyWatched" onchange="scheduleRulePreview()" /> Only Watched (Rewatch)</label>
        <label title="Removes duplicate file paths or titles if multiple sources return the same item."><input type="checkbox" id="edDedup" checked onchange="scheduleRulePreview()" /> Deduplicate</label>
        <label title="Suppresses channel bug and info overlays on this channel even when global overlays are enabled."><input type="checkbox" id="edNoOverlay" /> Disable Overlay</label>
        <label title="Hides the corner channel bug logo on this channel even when global Channel Bug is enabled."><input type="checkbox" id="edNoBug" /> Hide Channel Bug</label>
        <label title="Automatically turns on subtitles whenever this channel starts playing."><input type="checkbox" id="edForceSubs" /> Force Subtitles</label>
        <label title="Prevents PseudoTV playback on this channel from scrobbling to Trakt."><input type="checkbox" id="edNoTrakt" /> Disable Trakt</label>
        <label title="Restores Kodi's original watched status after PseudoTV finishes playing an item on this channel."><input type="checkbox" id="edRollback" /> Rollback Watched</label>
        <label title="Briefly displays the program info / OnNext banner when tuning into this channel."><input type="checkbox" id="edInfoTune" /> Info on Tune</label>
        <label title="Uses EDL markers (if present) to automatically skip show intros on this channel."><input type="checkbox" id="edSkipIntro" /> Skip Intro (EDL)</label>
        <label title="Inserts mid-roll filler breaks at EDL commercial/scene markers when available."><input type="checkbox" id="edCommercialBreak" /> EDL Mid-Rolls</label>
        <label title="Keeps this channel in your studio list but hides it from the M3U/XMLTV guide sent to Kodi PVR."><input type="checkbox" id="edHideCh" /> Hide from M3U/XMLTV</label>
        <label title="Omit this channel from Live TV / EPG and publish its lineup into Kodi PVR → Recordings as an on-demand folder."><input type="checkbox" id="edMediaVod" /> Publish as VOD / Recordings</label>
        <label title="Keep this channel in XMLTV/editor but omit it from the M3U playlist."><input type="checkbox" id="edExcludeM3u" /> Exclude from M3U</label>
        <label title="Keep this channel in M3U/editor but omit its programmes from the XMLTV guide."><input type="checkbox" id="edExcludeXmltv" /> Exclude from XMLTV</label>
      </div>
    </details>
    <div id="edLiveStats" class="badge" style="display:none;margin-bottom:8px;padding:6px 10px"></div>
    <div id="edDraftNote" class="badge" style="display:none;margin-bottom:8px;padding:7px 10px;border-color:var(--accent);color:var(--text);line-height:1.4"></div>
    <div id="previewBox" class="codebox" style="display:none;margin-bottom:10px"></div>
    <div class="toolbar" style="justify-content:flex-end;margin:0;flex-wrap:wrap;gap:6px">
      <div style="display:flex;align-items:center;gap:5px;margin-right:auto;flex-wrap:wrap">
        <select id="edPresetSelect" style="min-width:130px" title="Saved rule &amp; overlay presets (e.g. Late Night CRT, Kids Safe) — apply or save reusable channel configurations"><option value="default">Default Preset</option></select>
        <button class="sec" type="button" onclick="copyChannelPreset()" title="Save this channel's rules, overlay &amp; filler as a named preset">Save Preset</button>
        <button class="sec" type="button" onclick="pasteChannelPreset()" title="Apply selected preset onto this channel">Apply Preset</button>
        <button class="sec" type="button" onclick="deleteSelectedPreset()" title="Delete selected preset">&#10005;</button>
      </div>
      <button class="sec" type="button" onclick="previewEditor()" title="Test-build this channel's sources and rules to preview the resulting lineup">Preview Lineup</button>
      <button class="sec" type="button" onclick="closeEditor(true)" title="Close without saving changes">Cancel</button>
      <button id="edSaveBtn" type="button" onclick="saveEditor()" title="Save channel configuration and update the guide">Save Channel</button>
    </div>
  </div>
</div>

<!-- EPG PROGRAMME DETAIL MODAL -->
<div class="modal-bg" id="epgDetailModal" onclick="if(event.target===this)closeEpgDetail()">
  <div class="modal">
    <div class="epg-det-top">
      <div class="epg-det-ch">
        <img id="epgDetChLogo" class="logo-sm" src="" alt="" style="margin-right:2px" />
        <span id="epgDetChName">Channel</span>
      </div>
      <div style="display:flex;gap:6px;align-items:center">
        <span id="epgDetStatus" class="pill">LIVE</span>
        <span id="epgDetGenre" class="badge"></span>
      </div>
    </div>
    <div class="epg-det-body">
      <img id="epgDetThumb" class="epg-det-thumb" src="" alt="" />
      <div>
        <h3 id="epgDetTitle" class="epg-det-title"></h3>
        <div id="epgDetSub" class="epg-det-sub"></div>
        <div id="epgDetTime" style="font-size:0.82rem;color:var(--muted);margin-bottom:8px"></div>
        <div id="epgDetChips" class="epg-det-chips"></div>
        <div id="epgDetPlot" class="epg-det-plot"></div>
      </div>
    </div>
    <div id="epgDetMsg" class="epg-det-msg"></div>
    <div class="toolbar" style="justify-content:space-between;margin:14px 0 0">
      <div class="toolbar" style="margin:0">
        <button id="epgBtnPlay" class="blue" onclick="epgDetailPlay()" title="Start playback on Kodi (live seek for current show, or VOD from start for past/future shows)">&#9654; Watch on Kodi</button>
        <button id="epgBtnAutoTune" onclick="epgDetailTimer('watch')" title="Automatically switch Kodi to this channel when the show begins">&#9200; Auto-Tune Timer</button>
        <button id="epgBtnRecTimer" class="sec" onclick="epgDetailTimer('record')" title="Schedule a DVR recording timer for when this show airs">&#9210; Schedule Recording</button>
        <button id="epgBtnDvrNow" class="sec" onclick="epgDetailRecord()" title="Save this item directly to your DVR Recordings list">+ Save to DVR</button>
      </div>
      <div class="toolbar" style="margin:0">
        <button class="sec" onclick="epgDetailEditChannel()" title="Open this channel in the Channel Editor">Edit Channel</button>
        <button class="sec" onclick="closeEpgDetail()" title="Close programme details">Close</button>
      </div>
    </div>
  </div>
</div>

<!-- SMART PICKS & TRAKT MODAL -->
<div class="modal-bg" id="smartPicksModal">
  <div class="modal">
    <h2>Smart Picks &amp; Channel Builder</h2>
    <div class="inst-tabs" id="spTabs" style="margin-bottom:12px">
      <button type="button" class="inst-tab active" data-sp="ai" onclick="switchSmartPickTab('ai', this)" title="Describe a channel in plain English using OpenRouter AI or local library matching">Create with AI</button>
      <button type="button" class="inst-tab" data-sp="library" onclick="switchSmartPickTab('library', this)" title="Search your local Kodi library by mood, decade, genre, or runtime">Ask Your Library</button>
      <button type="button" class="inst-tab" data-sp="lists" onclick="switchSmartPickTab('lists', this)" title="Match public or personal Trakt and MDBList lists to your Kodi library">Trakt &amp; MDBList</button>
    </div>

    <div id="sp-pane-ai" class="sp-pane card" style="margin-bottom:12px">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px">
        <p style="margin:0;color:var(--muted);font-size:0.8rem">Describe the channel you want. Uses <strong>OpenRouter AI</strong> if configured, or <strong>local library matching</strong> with no key.</p>
        <div style="display:flex;align-items:center;gap:6px">
          <span id="aiKeyBadge" class="badge" style="display:none"></span>
          <button id="aiKeyCfgBtn" type="button" class="sec" onclick="goToAiKeySetting()" title="Open Settings → AI &amp; Integrations to enter your OpenRouter API Key">AI Key</button>
        </div>
      </div>
      <div class="toolbar" style="margin-bottom:8px">
        <input id="aiPromptInput" placeholder='e.g. "90s sci-fi shows after 8pm" or "Cozy family movies"' style="flex:1;min-width:220px" onkeydown="if(event.key==='Enter')runAiChannelSearch()" title="Describe the genre, era, mood, or shows you want on this channel" />
        <button class="blue" type="button" onclick="runAiChannelSearch()" title="Generate and preview a channel matched against your Kodi library">Generate &amp; Preview</button>
        <button class="sec" type="button" onclick="generateAiPack()" title="Generate a themed 3-channel pack from this prompt (e.g. Prime, Late Night, Classics)">Build 3-Ch Pack</button>
      </div>
      <div id="aiPackBox" class="card" style="display:none;margin-bottom:10px"></div>
      <div id="aiReviewBox" class="card" style="display:none;margin-bottom:10px">
        <div class="grid2">
          <div class="field"><label title="Editable name for the generated channel">Channel Name</label><input id="aiRevName" /></div>
          <div class="field"><label title="Editable channel number in your guide">Channel #</label><input id="aiRevNum" type="number" step="0.1" /></div>
        </div>
        <div class="grid2">
          <div class="field"><label title="EPG category groups assigned to this channel">Groups</label><input id="aiRevGroups" /></div>
          <div class="field"><label title="Source resolution method chosen by the builder">Source Type</label><input id="aiRevSrcType" readonly /></div>
        </div>
        <div class="field"><label title="Library paths and filters selected for this channel">Generated Source Paths</label><div id="aiRevPaths" class="codebox" style="max-height:90px;overflow-y:auto"></div></div>
        <div class="field" style="margin-bottom:0"><label title="Schedule rules applied to this channel">Rules</label><div id="aiRevRules" style="font-size:0.82rem;color:var(--muted)"></div></div>
      </div>
      <div id="aiPreviewBox" class="codebox" style="display:none;margin-bottom:10px;max-height:190px;overflow-y:auto"></div>
      <div id="aiBuildMsg" class="epg-det-msg" style="margin-bottom:0"></div>
      <div class="toolbar" style="justify-content:flex-end;margin:6px 0 0">
        <button id="aiBtnPreview" class="sec" type="button" style="display:none" onclick="previewAiBuild()" title="Re-check which items in your Kodi library match this generated channel">Refresh Preview</button>
      </div>
    </div>

    <div id="sp-pane-library" class="sp-pane card" style="display:none;margin-bottom:12px">
      <p style="margin:0 0 8px;color:var(--muted);font-size:0.8rem">Search your local Kodi library by mood, decade, genre, or runtime (no API key needed), then uncheck any picks you don't want before clicking <strong>+ Make Channel</strong>.</p>
      <div class="toolbar" style="margin-bottom:8px">
        <input id="spPrompt" placeholder='e.g. "Which movies are good on a Friday?" or "Unwatched 90s sci-fi"' style="flex:1;min-width:220px" onkeydown="if(event.key==='Enter')runSmartPicks()" title="Ask for recommendations by mood, decade, genre, runtime, or unwatched status" />
        <button class="blue" onclick="runSmartPicks()" title="Search your local Kodi library for matching picks and total runtime">Find Picks</button>
      </div>
      <div id="spResults" class="codebox" style="display:none;max-height:220px;overflow-y:auto"></div>
    </div>

    <div id="sp-pane-lists" class="sp-pane card" style="display:none;margin-bottom:12px">
      <p style="margin:0 0 8px;color:var(--muted);font-size:0.8rem"><strong>Public URLs work with no key</strong> (e.g. <code>https://mdblist.com/lists/user/slug</code> or <code>trakt://...</code>). Link Trakt or add an MDBList key for private/user lists.</p>
      <div class="toolbar" style="margin-bottom:8px">
        <button class="sec" onclick="previewPresetLists('trending/movies', 'Trending Movies')" title="Preview combined Trakt &amp; MDBList trending movies matched to your library">Trending Movies</button>
        <button class="sec" onclick="previewPresetLists('popular/movies', 'Popular Movies')" title="Preview combined Trakt &amp; MDBList popular movies matched to your library">Popular Movies</button>
        <button class="sec" onclick="previewPresetLists('trending/shows', 'Trending TV')" title="Preview combined Trakt &amp; MDBList trending TV shows matched to your library">Trending TV</button>
        <button class="sec" onclick="previewPresetLists('popular/shows', 'Popular TV')" title="Preview combined Trakt &amp; MDBList popular TV shows matched to your library">Popular TV</button>
        <button class="blue trakt-link-btn" onclick="openTraktAuthModal()" title="Connect your Trakt account via QR code or device code">Link Trakt (QR / Mobile)</button>
        <button class="sec" onclick="goToMdblistKeySetting()" title="Open Settings → AI &amp; Integrations to enter your MDBList API Key">MDBList Key</button>
      </div>
      <div class="toolbar" style="margin-bottom:8px">
        <input id="traktSearchInput" placeholder='Search Trakt &amp; MDBList lists (e.g. "90s", "marvel", "top 250")...' onkeydown="if(event.key==='Enter')searchTraktLists()" style="flex:1;min-width:220px" title="Search public lists across Trakt and MDBList by keyword" />
        <button class="blue" onclick="searchTraktLists()" title="Search public Trakt &amp; MDBList lists for your query">Search Lists</button>
        <button class="sec" onclick="searchTraktLists('')" title="Browse trending public lists from Trakt &amp; MDBList">Trending Lists</button>
        <button class="sec" onclick="loadMyLists()" title="Load your personal/liked lists from Trakt and MDBList">My Lists</button>
      </div>
      <div id="traktSearchLists" class="lib-items" style="display:none;max-height:130px;overflow-y:auto;background:rgba(0,0,0,0.25);border:1px solid var(--border);border-radius:6px;margin-bottom:8px"></div>
      <div class="toolbar" style="margin-bottom:6px">
        <input id="traktUrl" placeholder="Or paste Trakt or MDBList URL (https://trakt.tv/users/.../lists/... or https://mdblist.com/lists/...)" style="flex:1;min-width:220px" title="Paste any public Trakt or MDBList list URL or trakt:// / mdblist:// path" />
        <button class="blue" onclick="previewTraktList(document.getElementById('traktUrl').value, '')" title="Match the selected list against your Kodi library by IMDb/TMDB/TVDB ID">Match Library</button>
      </div>
      <div id="traktResults" class="codebox" style="display:none;max-height:150px;overflow-y:auto"></div>
    </div>

    <div class="toolbar" style="justify-content:space-between;margin:0">
      <button class="sec" onclick="document.getElementById('smartPicksModal').classList.remove('open')" title="Close without creating a channel">Close</button>
      <button id="btnUnifiedMakeChannel" class="blue" type="button" onclick="makeChannelFromSmartPicker()" title="Create a channel from the active tab (AI prompt/pack, Library picks, or Trakt/MDBList)">+ Make Channel</button>
    </div>
  </div>
</div>

<!-- TRAKT QR & MOBILE SETUP MODAL -->
<div class="modal-bg" id="traktAuthModal" onclick="if(event.target===this)closeTraktAuthModal()">
  <div class="modal" style="max-width:560px">
    <h2>Authorize Trakt Device</h2>
    <div style="display:flex;gap:16px;align-items:center;flex-wrap:wrap;margin-bottom:14px">
      <img id="traktQrImg" src="" alt="Trakt QR" style="width:170px;height:170px;border-radius:8px;background:#fff;padding:6px;border:1px solid var(--border)" />
      <div style="flex:1;min-width:230px;font-size:0.86rem;line-height:1.45">
        <p id="traktDevicePrompt" style="margin:0 0 8px;color:var(--text)">Scan the QR code or click below to authorize on Trakt:</p>
        <div id="traktDeviceCodeBox" class="codebox" style="display:none;margin-bottom:8px;font-size:1.25rem;letter-spacing:3px;text-align:center;color:var(--accent);font-weight:700"></div>
        <div id="traktDeviceStatus" style="font-size:0.8rem;color:var(--muted);margin-bottom:10px"></div>
        <div class="toolbar" style="margin:0">
          <a id="traktAuthLink" href="https://trakt.tv/activate" target="_blank" rel="noopener" style="display:inline-block;background:var(--accent);color:#001a2d;padding:8px 14px;border-radius:6px;font-weight:700;text-decoration:none;font-size:0.84rem" title="Open Trakt's device activation page in a new tab">Open Authorize Page &rarr;</a>
          <button type="button" class="sec" onclick="startTraktDeviceFlow()" title="Generate a fresh QR &amp; activation code">New Code</button>
        </div>
      </div>
    </div>
    <details class="lib-grp" style="margin-bottom:10px;border:1px solid var(--border);border-radius:6px;padding:4px 8px;background:rgba(0,0,0,0.2)">
      <summary><span>Advanced: Custom Trakt App &amp; Manual Username</span><span class="cnt">optional</span></summary>
      <div class="grid2" style="margin-top:8px">
        <div class="field"><label title="Optional custom Trakt OAuth Client ID (leave blank for built-in default).">Custom Trakt Client ID</label><input id="traktModalCid" placeholder="Optional override (built-in by default)" oninput="refreshTraktQr()" /></div>
        <div class="field"><label title="Optional custom Trakt OAuth Client Secret matching your Client ID.">Custom Trakt Client Secret</label><input id="traktModalSecret" type="password" placeholder="Optional Client Secret" /></div>
      </div>
      <div class="field"><label title="Your Trakt username for fetching personal/liked lists.">Trakt Username (Auto-filled on Auth, or enter manually)</label><input id="traktModalUser" placeholder="Your Trakt username" /></div>
      <div class="toolbar" style="justify-content:flex-end;margin:0 0 6px">
        <button type="button" onclick="saveTraktAuthModal()" title="Save Trakt credentials and start device authorization">Save &amp; Connect</button>
      </div>
    </details>
    <div class="toolbar" style="justify-content:flex-end;margin:8px 0 0">
      <button class="sec" type="button" onclick="closeTraktAuthModal()" title="Close Trakt setup">Close</button>
    </div>
  </div>
</div>

<!-- FIRST-TIME WELCOME MODAL -->
<div class="modal-bg" id="welcomeModal" onclick="if(event.target===this)closeWelcomeModal()">
  <div class="modal" style="max-width:740px">
    <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px">
      <div>
        <h2 style="margin-bottom:4px">Welcome to PseudoTV Live Channel Studio</h2>
        <p style="margin:0;color:var(--muted);font-size:0.86rem">Turn your Kodi library into live, always-on TV channels with EPG schedules, overlays, and multi-room sync.</p>
      </div>
      <span class="pill">Quick Start</span>
    </div>
    <div class="welcome-grid">
      <div class="welcome-step">
        <h4><span class="ws-num">1</span>Build Your Lineup</h4>
        <p>Click <b>Autotune</b> to scan your Kodi library automatically, or use <b>+ New Channel</b> / <b>+ Smart Picks</b> (AI, Trakt, Dynamic XSP) to craft custom channels.</p>
      </div>
      <div class="welcome-step">
        <h4><span class="ws-num">2</span>Watch in Kodi PVR</h4>
        <p>Your channels stream straight into <b>Kodi &rarr; TV</b> (IPTV Simple). Preview what's airing anytime in <b>Live EPG Guide</b> and click <b>Rebuild Guide</b> after big edits.</p>
      </div>
      <div class="welcome-step">
        <h4><span class="ws-num">3</span>Customize &amp; Sync</h4>
        <p>Add trailers, bumpers, or channel bugs inside the Channel Editor. Use <b>Multiroom Proxy</b> to link or auto-sync other Kodi boxes on your LAN.</p>
      </div>
    </div>
    <div class="welcome-tips">
      <strong>Good to know before you start:</strong>
      <ul>
        <li><b>Multi-Box Control Bar:</b> The <b>This Box / Peer</b> pills at the top let you click any Kodi box on your LAN to inspect or edit its channels, guide, and settings right from this window.</li>
        <li><b>Form Hints (&#9432;):</b> Hover or tap any label with <b>&#9432;</b> inside the Channel Editor or Settings for plain-English explanations of what each option does.</li>
        <li><b>Storage &amp; Performance:</b> On lower-storage Android/Shield boxes, consider setting a USB/NAS <b>User Folder</b> and keeping Kodi PVR Guide Days to <b>1–2 days</b> for snappy loading.</li>
        <li><b>Seasonal Calendar:</b> Customize holiday/seasonal dates, keywords, and emoji logos—all editable in the <b>Seasonal Calendar</b> tab.</li>
        <li><b>Backups &amp; Wiki:</b> Export or restore full channel/settings backups in <b>Backup &amp; System</b>, and open <b>Help &amp; About</b> anytime for the complete user wiki.</li>
      </ul>
    </div>
    <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
      <label style="display:flex;align-items:center;gap:7px;font-size:0.83rem;color:var(--muted);cursor:pointer">
        <input type="checkbox" id="welcomeDontShowChk" checked />
        <span>Don't show this welcome again</span>
      </label>
      <div class="toolbar" style="margin:0">
        <button type="button" class="sec" onclick="startUiTour()" title="Step through key buttons and form hints in the UI">Start Interactive Tour &rarr;</button>
        <button type="button" class="blue" onclick="closeWelcomeModal()" title="Dismiss welcome and start using Channel Studio">Get Started</button>
      </div>
    </div>
  </div>
</div>

<!-- INTERACTIVE UI TOUR POPOVER -->
<div id="uiTourTip" class="tour-tip" role="dialog" aria-live="polite">
  <div class="tour-tip-hd">
    <b id="tourTipTitle"></b>
    <span id="tourTipStep" class="tour-tip-step"></span>
  </div>
  <div id="tourTipBody" class="tour-tip-body"></div>
  <div class="tour-tip-ft">
    <button type="button" class="sec" style="padding:4px 9px;font-size:0.78rem" onclick="endUiTour()">Skip</button>
    <div style="display:flex;gap:6px">
      <button type="button" id="tourPrevBtn" class="sec" style="padding:4px 10px;font-size:0.78rem" onclick="stepUiTour(-1)">Back</button>
      <button type="button" id="tourNextBtn" class="blue" style="padding:4px 11px;font-size:0.78rem" onclick="stepUiTour(1)">Next</button>
    </div>
  </div>
</div>

<script>
let STATE = { channels: [], status: null, localStatus: 'unknown', localHostName: '', libLoaded: false, editingId: null, seasonYear: new Date().getFullYear(), seasonMonth: new Date().getMonth() + 1, activePeer: '', activePeerName: 'This Box', peers: [] };

function apiUrl(p) {
  if (!STATE.activePeer) return p;
  return '/api/peer-proxy?peer=' + encodeURIComponent(STATE.activePeer) + '&path=' + encodeURIComponent(p);
}

function validHostLabel(v) {
  const s = String(v || '').trim();
  const low = s.toLowerCase();
  if (!s || low === 'localhost' || low === 'localhost.localdomain' || low === '127.0.0.1' || low === '::1') return '';
  return s;
}

function renderInstanceTabs() {
  const bar = document.getElementById('instanceTabs');
  if (!bar) return;
  const hostName = validHostLabel(STATE.localHostName) || ((!STATE.activePeer && STATE.status && STATE.status.system && (validHostLabel(STATE.status.system.friendly_name) || validHostLabel(STATE.status.system.hostname))) || '');
  const localLabel = (hostName && hostName !== 'This Box') ? `${hostName} (This Box)` : 'This Box';
  const localStatus = STATE.localStatus || (STATE.status ? 'online' : 'unknown');
  const localDetail = localStatus === 'online' ? 'Online' : (localStatus === 'offline' ? 'Offline' : 'Status Unknown');
  const tabs = [{ url: '', label: localLabel, status: localStatus, detail: localDetail }];
  const nowSec = Math.floor(Date.now() / 1000);
  for (const p of (STATE.peers || [])) {
    if (p && p.url) {
      const st = p.status || 'unknown';
      const ls = Number(p.last_seen || 0);
      if ((st === 'offline' || st === 'error') && ls > 0 && (nowSec - ls) > 1800 && STATE.activePeer !== p.url) {
        continue;
      }
      const rawName = (p.name && p.name !== p.url && validHostLabel(p.name)) ? p.name : ((p.stats && (validHostLabel(p.stats.friendly_name) || validHostLabel(p.stats.hostname))) || '');
      const addr = p.ip ? (p.ip + ':' + (p.port || 50001)) : p.url;
      tabs.push({
        url: p.url,
        label: rawName ? `${rawName} (${addr})` : addr,
        status: p.status || 'unknown',
        detail: p.status_detail || p.status || 'Unknown',
      });
    }
  }
  bar.innerHTML = tabs.map(t => {
    const cls = STATE.activePeer === t.url ? 'inst-tab active' : 'inst-tab';
    const dotCls = (t.status === 'online') ? 'online' : ((t.status === 'offline' || t.status === 'error') ? 'offline' : 'unknown');
    const safeUrl = t.url.replace(/'/g, "\\'");
    const safeLbl = t.label.replace(/'/g, "\\'");
    const safeTitle = String(t.detail || dotCls).replace(/"/g, '&quot;');
    return `<button type="button" class="${cls}" onclick="selectInstance('${safeUrl}','${safeLbl}')" title="${safeTitle}"><span class="inst-dot ${dotCls}"></span>${t.label}</button>`;
  }).join('') + `<button type="button" class="inst-tab" onclick="refreshPeers()" title="Scan LAN for enabled instances">&#8635; Scan Peers</button>`;

  const banner = document.getElementById('activePeerBanner');
  if (banner) {
    if (STATE.activePeer) {
      banner.style.display = 'inline-block';
      banner.textContent = `Editing Remote Instance: ${STATE.activePeerName} (${STATE.activePeer})`;
    } else {
      banner.style.display = 'none';
    }
  }
  syncOfflineLockUI();
}

let _wasInstanceOffline = false;
function syncOfflineLockUI() {
  let isOffline = false;
  let label = 'This Box';
  if (!STATE.activePeer) {
    isOffline = STATE.localStatus === 'offline';
    label = STATE.localHostName || 'This Box';
  } else {
    const p = (STATE.peers || []).find(x => x.url === STATE.activePeer);
    isOffline = Boolean(p && (p.status === 'offline' || p.status === 'error'));
    label = (p && p.name) || STATE.activePeerName || STATE.activePeer;
  }
  document.body.classList.toggle('instance-offline', isOffline);
  const offBanner = document.getElementById('offlinePeerBanner');
  if (offBanner) {
    if (isOffline) {
      const switchBtn = STATE.activePeer
        ? `<button class="sec" onclick="selectInstance('','This Box')">Switch to This Box</button>`
        : '';
      offBanner.style.display = 'flex';
      offBanner.innerHTML = `<span><b>Instance Offline:</b> ${escHtml(label)} is unreachable. Channels, Guide, DVR, Seasonal, and Settings are locked until it comes back online.</span><span style="display:flex;gap:8px;flex-wrap:wrap"><button class="sec" onclick="selectInstance(STATE.activePeer, STATE.activePeerName)">Retry</button>${switchBtn}</span>`;
    } else {
      offBanner.style.display = 'none';
      offBanner.innerHTML = '';
    }
  }
  const saveBtn = document.getElementById('edSaveBtn');
  const draftNote = document.getElementById('edDraftNote');
  const modalOpen = document.getElementById('editorModal')?.classList.contains('open');
  if (saveBtn) {
    saveBtn.disabled = isOffline;
    saveBtn.title = isOffline ? 'Kodi offline — draft saved locally in your browser' : 'Save channel configuration and update the guide';
  }
  if (modalOpen && draftNote) {
    if (isOffline) {
      saveChannelDraftNow();
      draftNote.style.display = 'block';
      draftNote.style.borderColor = 'var(--red)';
      draftNote.innerHTML = '<b>Kodi Offline:</b> Your unsaved channel edits are saved locally in this browser and can be restored when Kodi comes back online.';
    } else if (_wasInstanceOffline) {
      draftNote.style.display = 'block';
      draftNote.style.borderColor = 'var(--green)';
      draftNote.innerHTML = '<b>Back Online:</b> Connection restored — review your changes and click <b>Save Channel</b> to apply.';
    }
  }
  const wasOffline = _wasInstanceOffline;
  _wasInstanceOffline = isOffline;
  if (!isOffline) {
    renderDraftRestoreBanner();
    if (wasOffline) retryFailedImages();
  }
}

function retryImg(img, fbUrl = '', hideOnFail = false) {
  if (!img) return;
  if (!img.dataset.origSrc) {
    img.dataset.origSrc = img.getAttribute('src') || '';
  }
  const orig = img.dataset.origSrc;
  const tries = parseInt(img.dataset.retryCount || '0', 10);
  if (orig && tries < 2) {
    const nextTry = tries + 1;
    img.dataset.retryCount = String(nextTry);
    const delay = nextTry === 1 ? 1500 : 4500;
    img.style.opacity = '0.35';
    setTimeout(() => {
      if (!img.isConnected) return;
      const sep = orig.includes('?') ? '&' : '?';
      img.onload = () => {
        img.style.display = '';
        img.style.opacity = '';
        delete img.dataset.imgFailed;
      };
      img.src = `${orig}${sep}_r=${nextTry}_${Date.now()}`;
    }, delay);
    return;
  }
  if (fbUrl && !img.dataset.fb) {
    img.dataset.fb = '1';
    if (img.src !== fbUrl) {
      img.src = fbUrl;
      return;
    }
  }
  img.dataset.imgFailed = '1';
  if (hideOnFail) img.style.display = 'none';
  else img.style.opacity = '0.2';
}

function retryFailedImages() {
  document.querySelectorAll('img[data-img-failed="1"]').forEach((img) => {
    const orig = img.dataset.origSrc;
    if (!orig) return;
    delete img.dataset.imgFailed;
    delete img.dataset.fb;
    img.dataset.retryCount = '0';
    img.style.display = '';
    img.style.opacity = '';
    const sep = orig.includes('?') ? '&' : '?';
    img.src = `${orig}${sep}_r=rec_${Date.now()}`;
  });
}
window.addEventListener('online', retryFailedImages);

const DRAFT_PREFIX = 'ptv_ch_draft::';
let _draftSaveTimer = null;

function draftPeerKey() {
  return (STATE.activePeer || 'local').replace(/[^a-zA-Z0-9_.-]/g, '_');
}

function draftStorageKey(chid) {
  return `${DRAFT_PREFIX}${draftPeerKey()}::${chid || 'new'}`;
}

function describeDraftChanges(baseObj, curObj) {
  const b = baseObj || {};
  const c = curObj || {};
  const changes = [];
  if ((b.name || '') !== (c.name || '')) changes.push(`Name: "${b.name || '(empty)'}" -> "${c.name || '(empty)'}"`);
  if (Number(b.number || 0) !== Number(c.number || 0)) changes.push(`Channel #: ${b.number || '?'} -> ${c.number || '?'}`);
  if (JSON.stringify(b.groups || []) !== JSON.stringify(c.groups || [])) changes.push(`Groups: ${(c.groups || []).join(', ') || 'none'}`);
  if ((b.source_type || '') !== (c.source_type || '')) changes.push(`Source Type: ${c.source_type || 'library'}`);
  if (JSON.stringify(b.source_paths || []) !== JSON.stringify(c.source_paths || [])) changes.push(`Source Paths (${(c.source_paths || []).length})`);
  for (const [k, lbl] of [['enabled', 'Enabled'], ['favorite', 'Favorite'], ['catchup', 'Catchup'], ['radio', 'Radio']]) {
    if (Boolean(b[k]) !== Boolean(c[k])) changes.push(`${lbl}: ${c[k] ? 'On' : 'Off'}`);
  }
  const br = b.rules || {};
  const cr = c.rules || {};
  const allRuleKeys = new Set([...Object.keys(br), ...Object.keys(cr)]);
  for (const rk of allRuleKeys) {
    if (JSON.stringify(br[rk]) !== JSON.stringify(cr[rk])) {
      const val = cr[rk] === undefined ? '(cleared)' : (typeof cr[rk] === 'object' ? JSON.stringify(cr[rk]) : String(cr[rk]));
      changes.push(`Rule ${rk}: ${val.length > 48 ? val.slice(0, 45) + '...' : val}`);
    }
  }
  return changes;
}

function saveChannelDraftNow() {
  try {
    if (!document.getElementById('editorModal')?.classList.contains('open')) return;
    const p = collectEditorPayload();
    if (!p) return;
    const key = draftStorageKey(STATE.editingId || 'new');
    const base = STATE.edBaseline || {};
    const changes = describeDraftChanges(base, p);
    if (!changes.length) {
      localStorage.removeItem(key);
      return;
    }
    localStorage.setItem(key, JSON.stringify({
      peer: STATE.activePeer || '',
      peerLabel: STATE.activePeerName || STATE.localHostName || 'This Box',
      channelId: STATE.editingId || '',
      savedAt: Date.now(),
      payload: p,
      changes,
    }));
  } catch (e) {}
}

function scheduleDraftSave() {
  if (_draftSaveTimer) clearTimeout(_draftSaveTimer);
  _draftSaveTimer = setTimeout(() => { _draftSaveTimer = null; saveChannelDraftNow(); }, 350);
}

function clearChannelDraft(chid) {
  try {
    localStorage.removeItem(draftStorageKey(chid || 'new'));
  } catch (e) {}
}

function listPeerDrafts() {
  const out = [];
  const pfx = `${DRAFT_PREFIX}${draftPeerKey()}::`;
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (!k || !k.startsWith(pfx)) continue;
      const d = JSON.parse(localStorage.getItem(k) || 'null');
      if (d && d.payload && Array.isArray(d.changes) && d.changes.length) out.push({ key: k, ...d });
    }
  } catch (e) {}
  out.sort((a, b) => (b.savedAt || 0) - (a.savedAt || 0));
  return out;
}

function renderDraftRestoreBanner() {
  const el = document.getElementById('draftRestoreBanner');
  if (!el) return;
  const drafts = listPeerDrafts();
  if (!drafts.length || document.body.classList.contains('instance-offline')) {
    el.style.display = 'none';
    el.innerHTML = '';
    return;
  }
  const rows = drafts.map(d => {
    const p = d.payload || {};
    const when = d.savedAt ? new Date(d.savedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '';
    const title = d.channelId ? `Channel ${p.number || '?'} (${p.name || d.channelId})` : `New Channel ${p.number || ''} (${p.name || 'Untitled'})`;
    const summary = (d.changes || []).map(x => `<li>${escHtml(x)}</li>`).join('');
    return `<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap;padding-top:4px;border-top:1px solid rgba(255,255,255,0.1)">
      <div style="flex:1;min-width:220px">
        <div><b>Unsaved Draft Restorable:</b> ${escHtml(title)} <span style="color:var(--muted);font-size:0.78rem">(saved ${escHtml(when)})</span></div>
        <ul style="margin:4px 0 0 18px;padding:0;font-size:0.8rem;color:var(--muted)">${summary}</ul>
      </div>
      <div style="display:flex;gap:8px;flex-shrink:0">
        <button type="button" class="blue" onclick="restoreChannelDraft('${escHtml(d.key)}')">Restore &amp; Review</button>
        <button type="button" class="sec" onclick="discardChannelDraft('${escHtml(d.key)}')">Discard</button>
      </div>
    </div>`;
  }).join('');
  el.style.display = 'flex';
  el.innerHTML = `<div><b>Saved Local Edits Found</b> — Review and save to Kodi or discard:</div>${rows}`;
}

async function restoreChannelDraft(storageKey) {
  try {
    const d = JSON.parse(localStorage.getItem(storageKey) || 'null');
    if (!d || !d.payload) return;
    const existing = d.channelId ? (STATE.channels || []).find(c => String(c.id) === String(d.channelId)) : null;
    await openEditor(existing || null, d);
  } catch (e) {}
}

function dismissStorageAdvisory() {
  try { localStorage.setItem('pstvl_hide_storage_warn', '1'); } catch (e) {}
  const warnEl = document.getElementById('cacheWarnBanner');
  if (warnEl) warnEl.style.display = 'none';
}

function discardChannelDraft(storageKey) {
  try { localStorage.removeItem(storageKey); } catch (e) {}
  renderDraftRestoreBanner();
}

function escHtml(s) {
  return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

async function selectInstance(peerUrl, peerName) {
  STATE.activePeer = peerUrl || '';
  STATE.activePeerName = peerName || 'This Box';
  STATE.libLoaded = false;
  STATE.browseStack = [];
  renderInstanceTabs();
  try {
    await loadAll();
  } catch (_e) {
    return;
  }
  if (document.getElementById('pane-guide')?.classList.contains('active')) loadGuide();
  if (document.getElementById('pane-dvr')?.classList.contains('active')) loadDvr();
  if (document.getElementById('pane-backup')?.classList.contains('active') && document.getElementById('sys-sub-settings')?.style.display !== 'none') loadSettings();
}

async function loadChannelsForActiveInstance() {
  try {
    const resp = await fetch(apiUrl('/api/channels'));
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    const chs = await resp.json();
    STATE.channels = chs.channels || [];
    if (STATE.activePeer) {
      const p = (STATE.peers || []).find(x => x.url === STATE.activePeer);
      if (p && p.status !== 'online') { p.status = 'online'; p.status_detail = 'Online'; renderInstanceTabs(); }
    }
  } catch (e) {
    STATE.channels = [];
    if (STATE.activePeer) {
      const p = (STATE.peers || []).find(x => x.url === STATE.activePeer);
      if (p) { p.status = 'error'; p.status_detail = 'Not working: ' + (e.message || 'unreachable'); renderInstanceTabs(); }
    }
  }
  renderChannels();
}

async function refreshPeers() {
  await loadPeers();
  renderInstanceTabs();
}

function switchSystemSub(name, el) {
  if (!el) el = document.querySelector(`#sysSubTabs .inst-tab[data-sys="${name}"]`);
  document.querySelectorAll('#sysSubTabs .inst-tab').forEach(b => b.classList.remove('active'));
  if (el) el.classList.add('active');
  const bDiv = document.getElementById('sys-sub-backup');
  const sDiv = document.getElementById('sys-sub-settings');
  if (bDiv) bDiv.style.display = (name === 'backup') ? '' : 'none';
  if (sDiv) sDiv.style.display = (name === 'settings') ? '' : 'none';
  if (name === 'settings') loadSettings();
}

function switchTab(name, el) {
  if (name === 'settings') {
    switchTab('backup');
    switchSystemSub('settings');
    return;
  }
  if (!el) el = document.querySelector(`.tab[data-tab="${name}"]`);
  if (!el || !document.getElementById('pane-' + name)) return;
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  document.querySelectorAll('.pane').forEach(p => p.classList.remove('active'));
  el.classList.add('active');
  document.getElementById('pane-' + name).classList.add('active');
  try { localStorage.setItem('pstvl_active_tab', name); } catch (e) {}
  if (name === 'guide') loadGuide();
  if (name === 'dvr') loadDvr();
  if (name === 'settings') loadSettings();
  if (name === 'seasonal') loadSeasonalMonth();
  if (name === 'multiroom') loadPeers();
  if (name === 'wiki') loadWikiIndex();
}

function stepSeasonMonth(delta) {
  let m = STATE.seasonMonth + delta;
  let y = STATE.seasonYear;
  if (m < 1) { m = 12; y -= 1; }
  if (m > 12) { m = 1; y += 1; }
  STATE.seasonYear = y;
  STATE.seasonMonth = m;
  loadSeasonalMonth();
}

async function loadSeasonalMonth() {
  const grid = document.getElementById('seasonMonthGrid');
  if (grid) grid.innerHTML = '<span class="busy-dots" style="color:var(--muted);padding:12px">Loading calendar</span>';
  try {
    const data = await fetch(apiUrl(`/api/seasonal/month?year=${STATE.seasonYear}&month=${STATE.seasonMonth}`)).then(r => r.json());
    document.getElementById('seasonMonthLabel').textContent = `${data.month_name} ${data.year}`;
    const todayIso = new Date().toISOString().slice(0, 10);
    const hdrs = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].map(h => `<div class="cal-head">${h}</div>`).join('');
    const cells = (data.days || []).map(d => {
      const cls = ['cal-cell', d.in_month ? '' : 'dim', d.custom ? 'custom' : '', d.date === todayIso ? 'today' : ''].filter(Boolean).join(' ');
      const badge = d.custom ? '<span class="badge" style="border-color:var(--green);color:#7ee787">Custom</span>' : `<span style="font-size:0.65rem;color:var(--muted)">${d.tier || ''}</span>`;
      const iconHtml = d.logo ? `<img class="cal-icon" src="${d.logo}" loading="lazy" alt="" onerror="retryImg(this,'',true)"/>` : '';
      const payload = JSON.stringify(d).replace(/'/g, '&#39;');
      return `<div class="${cls}" onclick='openSeasonEditor(${payload})'><div class="cal-date"><span>${d.day}</span>${badge}</div><div style="display:flex;align-items:center;gap:6px;margin-top:4px">${iconHtml}<div class="cal-name" style="margin-top:0">${d.name}</div></div><div class="cal-kw">${d.keyword || (d.genres || []).slice(0, 2).join(', ')}</div></div>`;
    }).join('');
    grid.innerHTML = hdrs + cells;
  } catch (e) {
    if (grid) grid.innerHTML = `<span style="color:#ff9f96;padding:12px">Failed to load seasonal calendar: ${escHtml(e.message || 'Unknown error')}</span>`;
  }
}

async function openSeasonEditor(d = null) {
  const box = document.getElementById('seasonEditBox');
  box.style.display = 'block';
  document.getElementById('seTitle').textContent = d ? `Edit Season: ${d.date}` : 'Add Custom Season';
  document.getElementById('seKey').value = d ? (d.date_key || d.mmdd || d.date) : '';
  document.getElementById('seName').value = d ? (d.name || '') : '';
  document.getElementById('seKeyword').value = d ? (d.keyword || '') : '';
  document.getElementById('seGenres').value = d ? (d.genres || []).join(', ') : 'Seasonal';
  document.getElementById('seTagline').value = d ? (d.tagline || '') : '';
  document.getElementById('seLogo').value = d ? (d.logo || '') : '';
  updateSeasonLogoPreview(document.getElementById('seLogo').value);
  document.getElementById('seDelBtn').style.display = (d && d.custom) ? 'inline-block' : 'none';
  document.getElementById('seTestOut').style.display = 'none';

  let spec = (d && d.query_spec) ? d.query_spec : null;
  if (!spec && d && (d.keyword || d.name)) {
    try {
      const res = await fetch('/api/seasonal/spec?keyword=' + encodeURIComponent(d.keyword || '') + '&name=' + encodeURIComponent(d.name || '')).then(r => r.json());
      spec = res.spec || null;
    } catch (e) {}
  }
  STATE.seasonSpec = {
    movies: Array.isArray(spec?.movies) ? [...spec.movies] : [],
    episodes: Array.isArray(spec?.episodes) ? [...spec.episodes] : [],
  };
  renderSeasonRules();
  box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function updateSeasonLogoPreview(url) {
  const img = document.getElementById('seLogoPreview');
  if (!img) return;
  const clean = (url || '').trim();
  if (clean) {
    img.src = clean;
    img.style.display = 'inline-block';
  } else {
    img.style.display = 'none';
    img.removeAttribute('src');
  }
}

function _describeKodiFilter(f) {
  if (!f || typeof f !== 'object') return 'All items';
  if (Array.isArray(f.and)) return f.and.map(_describeKodiFilter).join(' AND ');
  if (Array.isArray(f.or)) return '(' + f.or.map(_describeKodiFilter).join(' OR ') + ')';
  const vals = Array.isArray(f.value) ? f.value.join(', ') : String(f.value ?? '');
  return `${f.field || 'item'} ${f.operator || 'contains'} "${vals}"`;
}

function renderSeasonRules() {
  const list = document.getElementById('seRuleList');
  if (!list) return;
  const spec = STATE.seasonSpec || { movies: [], episodes: [] };
  const cards = [];
  for (const media of ['movies', 'episodes']) {
    const icon = media === 'movies' ? '🎬 Movies' : '📺 TV';
    (spec[media] || []).forEach((q, idx) => {
      const desc = _describeKodiFilter(q.filter);
      const sortLbl = q.sort?.method ? ` · Sort: ${q.sort.method}` : '';
      cards.push({ media, idx, text: `${icon}: ${desc}${sortLbl}` });
    });
  }
  list.innerHTML = '';
  if (!cards.length) {
    list.innerHTML = '<span style="color:var(--muted);font-size:0.8rem">No custom rules yet — uses Theme Keyword &amp; Genres automatically, or add rules below.</span>';
    return;
  }
  for (const c of cards) {
    const tag = document.createElement('span');
    tag.className = 'path-tag';
    const txt = document.createElement('span');
    txt.style.fontSize = '0.8rem';
    txt.textContent = c.text;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'tag-x';
    btn.textContent = '×';
    btn.title = 'Remove rule';
    btn.onclick = () => {
      STATE.seasonSpec[c.media].splice(c.idx, 1);
      renderSeasonRules();
    };
    tag.appendChild(txt);
    tag.appendChild(btn);
    list.appendChild(tag);
  }
}

function addSeasonFilterRule() {
  if (!STATE.seasonSpec) STATE.seasonSpec = { movies: [], episodes: [] };
  const mediaChoice = document.getElementById('sfMedia').value;
  const field = document.getElementById('sfField').value;
  const op = document.getElementById('sfOp').value;
  const vals = document.getElementById('sfVals').value.split(',').map(s => s.trim()).filter(Boolean);
  const sortMethod = document.getElementById('sfSort').value;
  if (!vals.length) { showToast('Enter one or more comma-separated keywords.', 'warn'); return; }
  const targets = mediaChoice === 'both' ? ['movies', 'episodes'] : [mediaChoice];
  for (const m of targets) {
    STATE.seasonSpec[m].push({
      sort: { method: (m === 'episodes' && sortMethod === 'random') ? 'episode' : sortMethod, order: 'ascending' },
      filter: { field, operator: op, value: vals },
    });
  }
  document.getElementById('sfVals').value = '';
  renderSeasonRules();
}

async function testSeasonFilter() {
  const spec = STATE.seasonSpec || { movies: [], episodes: [] };
  const out = document.getElementById('seTestOut');
  out.style.display = 'block';
  setInlineBusy(out, 'Checking your Kodi library');
  const res = await fetch('/api/seasonal/test', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      name: document.getElementById('seName').value.trim(),
      keyword: document.getElementById('seKeyword').value.trim(),
      genres: document.getElementById('seGenres').value.split(',').map(s => s.trim()).filter(Boolean),
      query_spec: spec,
    }),
  }).then(r => r.json());
  clearInlineBusy(out, `Matched ${res.count || 0} library items: ` + ((res.sample || []).join(' | ') || 'none'));
}

async function saveSeasonEntry() {
  const dateKey = document.getElementById('seKey').value.trim();
  const name = document.getElementById('seName').value.trim();
  if (!dateKey || !name) { showToast('Date Key and Theme Name are required.', 'warn'); return; }
  const spec = STATE.seasonSpec || { movies: [], episodes: [] };
  const querySpec = ((spec.episodes && spec.episodes.length) || (spec.movies && spec.movies.length)) ? spec : null;
  await withBusy('SAVING SEASONAL ENTRY...', async () => {
    await fetch('/api/seasonal/custom', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        date_key: dateKey,
        name,
        keyword: document.getElementById('seKeyword').value.trim(),
        genres: document.getElementById('seGenres').value.split(',').map(s => s.trim()).filter(Boolean),
        tagline: document.getElementById('seTagline').value.trim(),
        logo: document.getElementById('seLogo').value.trim(),
        query_spec: querySpec,
      }),
    });
    document.getElementById('seasonEditBox').style.display = 'none';
    await loadSeasonalMonth();
  }, 0);
}

async function deleteSeasonEntry() {
  const dateKey = document.getElementById('seKey').value.trim();
  if (!dateKey) return;
  await withBusy('DELETING SEASONAL ENTRY...', async () => {
    await fetch('/api/seasonal/custom/' + encodeURIComponent(dateKey), { method: 'DELETE' });
    document.getElementById('seasonEditBox').style.display = 'none';
    await loadSeasonalMonth();
  }, 0);
}

async function exportSeasonalPack() {
  try {
    const res = await fetch('/api/seasonal/custom').then(r => r.json());
    const seasons = res.custom_seasons || {};
    const count = Object.keys(seasons).length;
    if (!count) { showToast('No custom seasonal entries to export yet.', 'warn'); return; }
    const blob = new Blob([JSON.stringify({ custom_seasons: seasons }, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'pseudotv_seasonal_pack.json';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1500);
    showToast(`Exported ${count} custom seasonal event(s).`, 'success');
  } catch (e) {
    showToast('Export failed: ' + e.message, 'error');
  }
}

async function importSeasonalPack(input) {
  const f = input?.files?.[0];
  if (!f) return;
  try {
    const raw = JSON.parse(await f.text());
    const map = raw.custom_seasons && typeof raw.custom_seasons === 'object' ? raw.custom_seasons : raw;
    const entries = Object.entries(map || {}).filter(([k, v]) => k && v && typeof v === 'object' && !v._deleted);
    if (!entries.length) { showToast('No valid seasonal entries found in file.', 'warn'); return; }
    await withBusy('IMPORTING SEASONAL PACK...', async () => {
      for (const [date_key, ent] of entries) {
        await fetch('/api/seasonal/custom', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...ent, date_key }),
        });
      }
      await loadSeasonalMonth();
    }, 0);
    showToast(`Imported ${entries.length} seasonal event(s) and synced to peers.`, 'success');
  } catch (e) {
    showToast('Invalid seasonal pack JSON: ' + e.message, 'error');
  } finally {
    if (input) input.value = '';
  }
}

async function loadAll() {
  try {
    const [st, chs, pr] = await Promise.all([
      fetch(apiUrl('/api/status')).then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); }),
      fetch(apiUrl('/api/channels')).then(r => r.json()),
      fetch('/api/peers?probe=0').then(r => r.json()).catch(() => ({ peers: [] }))
    ]);
    STATE.status = st;
    if (!STATE.activePeer) {
      STATE.localStatus = (st && st.ok !== false) ? 'online' : 'offline';
      const ln = st && st.system && (validHostLabel(st.system.friendly_name) || validHostLabel(st.system.hostname));
      if (ln) STATE.localHostName = ln;
    }
    STATE.channels = chs.channels || [];
    STATE.peers = pr.peers || [];
    loadSavedPresets();
    if (STATE.activePeer) {
      const ap = STATE.peers.find(x => x.url === STATE.activePeer);
      if (ap && st && st.ok !== false) { ap.status = 'online'; ap.status_detail = 'Online'; }
    }
    renderInstanceTabs();
  } catch (e) {
    if (!STATE.activePeer) {
      STATE.localStatus = 'offline';
    } else {
      const ap = (STATE.peers || []).find(x => x.url === STATE.activePeer);
      if (ap) { ap.status = 'offline'; ap.status_detail = 'Offline: ' + (e.message || 'unreachable'); }
      STATE.channels = [];
      renderChannels();
    }
    renderInstanceTabs();
    throw e;
  }
  const st = STATE.status;
  const chs = { channels: STATE.channels };
  const m = st.memory;
  const sys = st.system || {};
  const kb = (m.total_payload_bytes / 1024).toFixed(1);
  const dbKb = ((sys.db_bytes || 0) / 1024).toFixed(1);
  const upMins = Math.floor((st.uptime_sec || 0) / 60);
  const pvrState = st.pvr_sync ? st.pvr_sync.state : 'unknown';
  const PVR_LABELS = {
    synced: ['Synced', 'var(--green)', 'Kodi PVR channels and EPG match PseudoTV Live.'],
    epg_pending: ['EPG Updating', 'var(--accent)', 'Channels loaded; waiting for Kodi to finish loading the XMLTV guide.'],
    m3u_mismatch: ['Needs Refresh', '#f5b041', 'Kodi PVR channel count differs from PseudoTV Live — reload PVR or Rebuild Guide.'],
    connection_error: ['PVR Offline', 'var(--red)', 'IPTV Simple could not reach the local M3U proxy.'],
    stale_pvr: ['Stale Guide', '#f5b041', 'Kodi still holds old channels while PseudoTV Live is empty.'],
    empty: ['No Channels', 'var(--muted)', 'No enabled Live TV channels yet.'],
    unknown: ['Checking...', 'var(--muted)', 'Waiting for PVR sync status.'],
  };
  const [pvrLabel, pvrColor, pvrTip] = PVR_LABELS[pvrState] || [pvrState, 'var(--accent)', ''];
  const vodChCount = STATE.channels.filter(c => c.enabled !== false && c.rules && c.rules.media_vod).length;
  const liveChCount = Math.max(0, (m.channels || 0) - vodChCount);
  document.getElementById('stats').innerHTML =
    `<div class="stat-card"><div class="stat-k">Channels</div><div class="stat-v">${liveChCount}${vodChCount ? ` <span style="font-size:0.85rem;color:var(--accent)">(+${vodChCount} VOD)</span>` : ''}</div><div class="stat-sub">${vodChCount ? `${liveChCount} Live Guide · ${vodChCount} Off-Guide VOD` : 'Active in RAM'}</div></div>` +
    `<div class="stat-card"><div class="stat-k">DVR / Timers / VOD</div><div class="stat-v">${m.recordings} / ${m.timers || 0} / ${vodChCount}</div><div class="stat-sub">Recordings · Timers · VOD Chs</div></div>` +
    `<div class="stat-card"><div class="stat-k">RAM / SQLite DB</div><div class="stat-v">${kb} KB</div><div class="stat-sub">DB on disk: ${dbKb} KB</div></div>` +
    `<div class="stat-card"><div class="stat-k">Instance Mode</div><div class="stat-v">${st.multiroom_client ? 'Multiroom Client' : 'Primary Host'}</div><div class="stat-sub">${st.multiroom_client ? (st.remote_server || 'Linked') : (validHostLabel(sys.friendly_name) || validHostLabel(sys.hostname) || 'Standalone')}</div></div>` +
    `<div class="stat-card" title="${escHtml(pvrTip)}"><div class="stat-k">PVR Sync</div><div class="stat-v" style="color:${pvrColor}">${escHtml(pvrLabel)}</div><div class="stat-sub">Uptime: ${upMins}m</div></div>`;
  const warnEl = document.getElementById('cacheWarnBanner');
  if (warnEl) {
    let hideWarn = false;
    try { hideWarn = localStorage.getItem('pstvl_hide_storage_warn') === '1'; } catch (e) {}
    const warns = [];
    if (sys.default_cache_on_profile) warns.push('Cache folder is on internal profile storage — repeated guide/artwork writes can cause flash wear, write amplification, or UI thrashing. Point <b>User Folder</b> to an external drive, RAM disk, or network share.');
    if (sys.file_export) warns.push('<b>Enable File Export</b> is ON — writing M3U/XMLTV files to disk adds extra write amplification alongside RAM serving.');
    if (warns.length && !hideWarn) {
      warnEl.style.display = 'flex';
      warnEl.innerHTML = `<span>&#9888; <b>Storage Advisory:</b> ${warns.join(' ')}</span><span style="display:flex;gap:6px;flex-shrink:0"><button type="button" class="sec" onclick="switchTab('settings');switchSettingsSub('general');">Open Storage Settings</button><button type="button" class="sec" onclick="dismissStorageAdvisory()" title="Hide this storage advisory warning">Hide</button></span>`;
    } else {
      warnEl.style.display = 'none';
    }
  }
  const sysGrid = [
    ['Hostname', validHostLabel(sys.hostname) || validHostLabel(sys.friendly_name) || '-'],
    ['OS & Arch', `${sys.os || '-'} (${sys.arch || '-'})`],
    ['Python', sys.python || '-'],
    ['Kodi Build', sys.kodi_build || 'Standalone'],
    ['Kodi Databases', sys.kodi_dbs || '-'],
    ['Proxy Port & Uptime', `:${sys.port || '-'} · ${upMins}m`],
    ['SSE Clients', sys.sse_clients ?? 0],
    ['AI Logos Cached', sys.ai_logos_cached ?? 0],
    ['Channel Logos Cached', sys.logos_cached ?? 0],
    ['Durations Cached', sys.durations_cached ?? 0],
    ['Trailers Cataloged', sys.trailers_cataloged ?? 0],
    ['Library / Trakt Cache', `${sys.library_cached ?? 0} / ${sys.trakt_cached ?? 0}`],
  ];
  document.getElementById('sysDetails').innerHTML = sysGrid.map(([k, v]) => `<div class="kv-item"><div class="k">${escHtml(k)}</div><div class="v">${escHtml(v)}</div></div>`).join('');

  const tot = Math.max(1, m.total_payload_bytes || 1);
  const segs = [
    ['EPG Blobs', m.epg_bytes || 0, '#5dade2'],
    ['Lineup Blobs', m.lineup_bytes || 0, '#2ea043'],
    ['StringTable', m.strings_bytes || 0, '#bb8fce'],
    ['Gzip Feed Cache', m.render_cache_gzip_bytes || 0, '#f5b041'],
  ];
  document.getElementById('ramBar').innerHTML = segs.map(([lbl, val, color]) =>
    `<div title="${lbl}: ${(val/1024).toFixed(1)} KB" style="width:${Math.max(2, Math.round((val/tot)*100))}%;background:${color}"></div>`
  ).join('');
  document.getElementById('ramLegend').innerHTML = segs.map(([lbl, _, color]) =>
    `<span class="epg-leg-chip"><span class="epg-leg-dot" style="background:${color}"></span>${lbl}</span>`
  ).join('');

  const ramGrid = [
    ['EPG Blobs', `${((m.epg_bytes || 0)/1024).toFixed(1)} KB`],
    ['Lineup Blobs', `${((m.lineup_bytes || 0)/1024).toFixed(1)} KB`],
    ['StringTable', `${((m.strings_bytes || 0)/1024).toFixed(1)} KB (${m.strings_count || 0})`],
    ['Gzip Feed Cache', `${((m.render_cache_gzip_bytes || 0)/1024).toFixed(1)} KB`],
    ['Programmes Packed', m.programmes || 0],
    ['Swapped to DB', `${m.swapped_epg || 0} EPG · ${m.swapped_lineups || 0} Lineups`],
    ['Page-Ins / Swap-Outs', `${m.page_ins || 0} / ${m.swap_outs || 0}`],
  ];
  document.getElementById('ramDetails').innerHTML = ramGrid.map(([k, v]) => `<div class="kv-item"><div class="k">${escHtml(k)}</div><div class="v">${escHtml(v)}</div></div>`).join('');
  const origin = location.origin;
  document.getElementById('urlM3u').textContent = origin + '/pseudotv.m3u';
  document.getElementById('urlXml').textContent = origin + '/pseudotv.xml';
  document.getElementById('urlGen').textContent = origin + '/genres.xml';
  renderChannels();
}

const SRC_LABELS = { library:'Library', predefined:'Smart Filter', xsp:'Smart Playlist', playlist:'Basic Playlist', plugin:'Plugin', upnp:'UPnP', iptv:'IPTV', trakt:'Smart Picker', seasonal:'Seasonal' };
const ORD_LABELS = { interleave:'Interleave', random:'Random', episode:'Episode Order', series_marathon:'Series Marathon', unwatched_first:'Unwatched First', recent_first:'Recent First', year:'Release Year', duration:'Runtime' };
function formatRulesList(r) {
  const bits = [];
  if (r.only_watched) bits.push('Rewatch');
  if (r.min_resolution) bits.push('≥' + String(r.min_resolution).toUpperCase());
  if (r.max_resolution) bits.push('≤' + String(r.max_resolution).toUpperCase());
  if (r.daypart) bits.push(r.daypart === 'day_family' ? 'Family Day' : 'Late Night');
  if (r.order && r.order !== 'default') bits.push(ORD_LABELS[r.order] || r.order);
  if (r.exclude_watched) bits.push('Unwatched');
  if (r.exclude_specials) bits.push('No Specials');
  if (r.rating_max) bits.push('Max ' + r.rating_max);
  if (r.rating_min) bits.push('★ ' + r.rating_min + '+');
  if (r.year_min || r.year_max) bits.push((r.year_min || '…') + '–' + (r.year_max || '…') + (r.strict_aired_year ? ' (strict air date)' : ''));
  if (r.guide_label) bits.push('Label: ' + r.guide_label);
  if (r.renumber) bits.push('#' + r.renumber);
  if (r.logo_override) bits.push('Custom logo');
  if (r.keyword_include) bits.push('+' + r.keyword_include);
  if (r.keyword_exclude) bits.push('-' + r.keyword_exclude);
  if (r.grid_align_min) bits.push(r.grid_align_min + 'm Grid');
  if (r.pin_lock) bits.push('PIN');
  return bits.length ? bits : ['Standard'];
}
function formatRulesSummary(r) {
  return formatRulesList(r).join(' · ');
}

function channelLogoUrl(rawLogo, chName) {
  const fallback = `/logos/${encodeURIComponent(chName || '')}.png?v=2`;
  const s = String(rawLogo || '').trim();
  const chosen = (new RegExp('^(https?:|/|data:)', 'i').test(s)) ? s : fallback;
  return (STATE.activePeer && chosen.startsWith('/')) ? apiUrl(chosen) : chosen;
}

let _renderChTimer = null;
function scheduleRenderChannels() {
  if (_renderChTimer) clearTimeout(_renderChTimer);
  _renderChTimer = setTimeout(() => { _renderChTimer = null; renderChannels(); }, 120);
}

function editChannelById(id) {
  const ch = (STATE.channels || []).find(c => String(c.id) === String(id));
  if (ch) openEditor(ch);
}

function renderChannels() {
  const q = (document.getElementById('searchBox').value || '').toLowerCase();
  const tbody = document.getElementById('chBody');
  const frag = document.createDocumentFragment();
  const issues = [];
  for (const c of STATE.channels) {
    const isEmptyGuide = c.enabled && !c.radio && !(c.rules && c.rules.media_vod) && !c.error && !c.now_playing && !(c.prog_count > 0);
    if (c.enabled && (c.error || isEmptyGuide)) {
      issues.push({
        id: c.id,
        number: c.number,
        name: c.name,
        reason: c.error ? String(c.error) : 'Empty guide (no upcoming programmes)',
      });
    }
    const hay = `${c.number} ${c.name} ${(c.groups||[]).join(' ')}`.toLowerCase();
    if (q && !hay.includes(q)) continue;
    const logo = channelLogoUrl(c.logo, c.name);
    const fb = channelLogoUrl('', c.name).replace(/'/g, "\\'");
    const onErr = `retryImg(this,'${fb}')`;
    const errBadge = c.error ? `<div class="badge err" title="${escHtml(c.error)}">Unavailable</div>` : '';
    const emptyBadge = isEmptyGuide ? `<span class="badge" style="color:#f8c471;border-color:#f39c12" title="No upcoming programmes built — check sources or click Rebuild Guide.">Empty Guide</span>` : '';
    const pinBadge = (c.rules && c.rules.pin_lock) ? `<span class="badge" title="Parental PIN required">PIN</span>` : '';
    const vodBadge = (c.rules && c.rules.media_vod) ? `<div class="badge" style="color:var(--accent);border-color:var(--accent)" title="Not on the Live TV guide — published in Kodi PVR → Recordings as on-demand VOD.">VOD / Recordings (Off-Guide)</div>` : '';
    const disBadge = !c.enabled ? `<span class="badge">Disabled</span>` : '';
    const srcLabel = SRC_LABELS[c.source_type] || c.source_type || 'Library';
    const ruleBadges = formatRulesList(c.rules || {}).map(b => `<span class="badge">${escHtml(b)}</span>`).join('');
    const tr = document.createElement('tr');
    tr.dataset.chid = c.id;
    const selSet = STATE.selectedChannelIds || (STATE.selectedChannelIds = new Set());
    const isSel = selSet.has(c.id);
    const dragHandle = !q ? `<span class="drag-hdl" title="Drag to reorder" style="cursor:grab;color:var(--muted);margin-right:4px;user-select:none">&#8942;&#8942;</span>` : '';
    tr.innerHTML =
      `<td><input type="checkbox" class="ch-sel" data-chid="${escHtml(c.id)}" ${isSel ? 'checked' : ''} onchange="toggleSelectChannel('${escHtml(c.id)}', this.checked)" /></td>` +
      `<td>${dragHandle}<b>${c.number}</b></td>` +
      `<td><img class="logo-sm" src="${logo}" alt="" loading="lazy" onerror="${onErr}"/><b>${escHtml(c.name)}</b> ${c.favorite ? '★' : ''} ${disBadge} ${vodBadge} ${pinBadge} ${emptyBadge} ${errBadge}</td>` +
      `<td>${escHtml((c.groups||[]).join(', '))}</td>` +
      `<td><div style="display:flex;flex-wrap:wrap;gap:4px"><span class="badge">${srcLabel}</span>${ruleBadges}</div></td>` +
      `<td>${escHtml(c.now_playing || '-')}</td>` +
      `<td><div class="ch-actions" style="display:flex;gap:6px;align-items:center">` +
        `<button class="sec" onclick="editChannelById('${escHtml(c.id)}')">Edit</button>` +
        `<button class="sec" onclick="cloneChannelById('${escHtml(c.id)}')" title="Duplicate this channel">Clone</button>` +
        `<button class="danger" onclick="delCh('${escHtml(c.id)}')">Delete</button>` +
      `</div></td>`;
    if (!q) {
      tr.draggable = true;
      tr.addEventListener('dragstart', (ev) => {
        STATE.dragChannelId = c.id;
        tr.style.opacity = '0.45';
        if (ev.dataTransfer) { ev.dataTransfer.effectAllowed = 'move'; ev.dataTransfer.setData('text/plain', c.id); }
      });
      tr.addEventListener('dragover', (ev) => {
        if (!STATE.dragChannelId || STATE.dragChannelId === c.id) return;
        ev.preventDefault();
        tr.style.outline = '2px dashed var(--accent)';
      });
      tr.addEventListener('dragleave', () => { tr.style.outline = ''; });
      tr.addEventListener('drop', (ev) => {
        ev.preventDefault();
        tr.style.outline = '';
        const srcId = STATE.dragChannelId || (ev.dataTransfer ? ev.dataTransfer.getData('text/plain') : '');
        STATE.dragChannelId = '';
        if (srcId && srcId !== c.id) reorderChannelsByDrop(srcId, c.id);
      });
      tr.addEventListener('dragend', () => { STATE.dragChannelId = ''; tr.style.opacity = ''; tr.style.outline = ''; });
    }
    frag.appendChild(tr);
    if (STATE.highlightChannelId && c.id === STATE.highlightChannelId) {
      tr.style.background = 'rgba(93,173,226,0.22)';
      tr.style.outline = '1px solid var(--accent)';
      setTimeout(() => {
        tr.scrollIntoView({ behavior: 'smooth', block: 'center' });
        STATE.highlightChannelId = '';
        setTimeout(() => { tr.style.background = ''; tr.style.outline = ''; }, 2400);
      }, 40);
    }
  }
  tbody.innerHTML = '';
  tbody.appendChild(frag);
  const hd = document.getElementById('chHealthDrop');
  const hb = document.getElementById('chHealthBadge');
  const hm = document.getElementById('chHealthMenu');
  if (hd && hb) {
    if (issues.length > 0) {
      hd.style.display = 'inline-block';
      hb.textContent = `${issues.length} need attention ▾`;
      hb.title = issues.map(it => `${it.number}. ${it.name}: ${it.reason}`).join('\\n') + '\\n\\nClick to inspect or edit.';
      if (hm) {
        hm.innerHTML = issues.map(it =>
          `<button type="button" class="sec" onclick="document.getElementById('chHealthMenu')?.classList.remove('open');editChannelById('${escHtml(it.id)}')" style="text-align:left;width:100%;padding:6px 8px;font-size:0.78rem;display:flex;flex-direction:column;gap:2px;background:rgba(255,255,255,0.04)">` +
          `<span><b>${escHtml(String(it.number))}. ${escHtml(it.name)}</b></span>` +
          `<span style="color:#f8c471;font-size:0.72rem;white-space:normal">${escHtml(it.reason)}</span></button>`
        ).join('');
      }
    } else {
      hd.style.display = 'none';
      if (hm) { hm.innerHTML = ''; hm.classList.remove('open'); }
    }
  }
  updateBulkBar();
}

function toggleSelectChannel(cid, checked) {
  if (!STATE.selectedChannelIds) STATE.selectedChannelIds = new Set();
  if (checked) STATE.selectedChannelIds.add(cid);
  else STATE.selectedChannelIds.delete(cid);
  updateBulkBar();
}

function toggleSelectAllChannels(checked) {
  if (!STATE.selectedChannelIds) STATE.selectedChannelIds = new Set();
  document.querySelectorAll('#chBody .ch-sel').forEach(cb => {
    const cid = cb.getAttribute('data-chid');
    cb.checked = !!checked;
    if (cid) {
      if (checked) STATE.selectedChannelIds.add(cid);
      else STATE.selectedChannelIds.delete(cid);
    }
  });
  updateBulkBar();
}

function clearChannelSelection() {
  if (STATE.selectedChannelIds) STATE.selectedChannelIds.clear();
  const sa = document.getElementById('chSelectAll');
  if (sa) sa.checked = false;
  document.querySelectorAll('#chBody .ch-sel').forEach(cb => { cb.checked = false; });
  updateBulkBar();
}

function updateBulkBar() {
  const bar = document.getElementById('chBulkBar');
  const cnt = document.getElementById('chBulkCount');
  const n = STATE.selectedChannelIds ? STATE.selectedChannelIds.size : 0;
  if (bar) bar.style.display = n > 0 ? 'flex' : 'none';
  if (cnt) cnt.textContent = `${n} selected`;
}

async function bulkToggleEnabled(enabled) {
  const ids = [...(STATE.selectedChannelIds || [])];
  if (!ids.length) return;
  const upserts = (STATE.channels || []).filter(c => ids.includes(c.id)).map(c => Object.assign({}, c, { enabled: !!enabled }));
  const res = await fetch(apiUrl('/api/channels/batch'), {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ upserts, deletes: [] })
  }).then(r => r.json());
  if (res.ok) {
    showToast(`${enabled ? 'Enabled' : 'Disabled'} ${upserts.length} channel(s).`, 'success');
    clearChannelSelection();
    loadAll();
  }
}

async function loadSavedPresets() {
  try {
    const res = await fetch(apiUrl('/api/presets')).then(r => r.json());
    if (res && res.ok && res.presets && typeof res.presets === 'object') {
      STATE.savedPresets = res.presets;
    }
  } catch (e) {}
  const presets = STATE.savedPresets || {};
  const names = Object.keys(presets).sort((a, b) => a === 'default' ? -1 : b === 'default' ? 1 : a.localeCompare(b));
  if (!names.length) names.push('default');
  for (const selId of ['edPresetSelect', 'bulkPresetSelect']) {
    const sel = document.getElementById(selId);
    if (!sel) continue;
    const prev = sel.value || 'default';
    sel.innerHTML = names.map(n => `<option value="${escHtml(n)}">${escHtml(n === 'default' ? 'Default Preset' : n)}</option>`).join('');
    sel.value = names.includes(prev) ? prev : names[0];
  }
}

async function _loadSavedDefaultPreset(name = 'default') {
  try {
    const res = await fetch(apiUrl('/api/presets')).then(r => r.json());
    if (res && res.ok && res.presets) {
      STATE.savedPresets = res.presets;
      if (res.presets[name]) return res.presets[name];
      if (res.presets.default) return res.presets.default;
    }
  } catch (e) {}
  if (STATE.savedPresets && STATE.savedPresets[name]) return STATE.savedPresets[name];
  if (STATE.copiedPreset) return STATE.copiedPreset;
  try { return JSON.parse(localStorage.getItem('pstvl_rule_preset') || 'null'); } catch (e) { return null; }
}

async function bulkApplyPreset() {
  const ids = [...(STATE.selectedChannelIds || [])];
  if (!ids.length) return;
  const pName = document.getElementById('bulkPresetSelect')?.value || 'default';
  const preset = await _loadSavedDefaultPreset(pName);
  if (!preset || !preset.rules) {
    showToast('Save a channel preset first in the Channel Editor.', 'info');
    return;
  }
  const upserts = (STATE.channels || []).filter(c => ids.includes(c.id)).map(c => {
    const copy = JSON.parse(JSON.stringify(c));
    copy.rules = Object.assign({}, copy.rules || {}, preset.rules);
    if (preset.filler_mode !== undefined && preset.filler_mode !== '') copy.filler_mode = preset.filler_mode;
    return copy;
  });
  const res = await fetch(apiUrl('/api/channels/batch'), {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ upserts, deletes: [] })
  }).then(r => r.json());
  if (res.ok) {
    showToast(`Applied preset "${pName}" to ${upserts.length} channel(s).`, 'success');
    clearChannelSelection();
    loadAll();
  }
}

async function reorderChannelsByDrop(srcId, targetId) {
  const list = [...(STATE.channels || [])];
  const fromIdx = list.findIndex(c => c.id === srcId);
  const toIdx = list.findIndex(c => c.id === targetId);
  if (fromIdx < 0 || toIdx < 0 || fromIdx === toIdx) return;
  const [moved] = list.splice(fromIdx, 1);
  list.splice(toIdx, 0, moved);
  const changed = [];
  list.forEach((ch, idx) => {
    const newNum = idx + 1;
    if (Number(ch.number) !== newNum) {
      ch.number = newNum;
      changed.push(ch);
    }
  });
  STATE.channels = list;
  renderChannels();
  if (!changed.length) return;
  try {
    const res = await fetch(apiUrl('/api/channels/batch'), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ upserts: changed, deletes: [] })
    }).then(r => r.json());
    if (res.ok) showToast(`Reordered ${changed.length} channel(s).`, 'success');
  } catch (e) {
    showToast('Failed to save channel order: ' + e.message, 'error');
  }
}

async function bulkRebuildChannels() {
  const ids = [...(STATE.selectedChannelIds || [])];
  if (!ids.length) return;
  const upserts = (STATE.channels || []).filter(c => ids.includes(c.id)).map(c => {
    const copy = JSON.parse(JSON.stringify(c));
    copy.rules = Object.assign({}, copy.rules || {}, { force_rebuild: true });
    return copy;
  });
  const res = await fetch(apiUrl('/api/channels/batch'), {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ upserts, deletes: [] })
  }).then(r => r.json());
  if (res.ok) {
    showToast(`Queued rebuild for ${upserts.length} channel(s).`, 'success');
    clearChannelSelection();
    loadAll();
  }
}

async function bulkDeleteChannels() {
  const ids = [...(STATE.selectedChannelIds || [])];
  if (!ids.length) return;
  if (!confirm(`Delete ${ids.length} selected channel(s)?`)) return;
  const res = await fetch(apiUrl('/api/channels/batch'), {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ upserts: [], deletes: ids })
  }).then(r => r.json());
  if (res.ok) {
    showToast(`Deleted ${ids.length} channel(s).`, 'success');
    clearChannelSelection();
    loadAll();
  }
}

function cloneChannelById(cid) {
  const src = (STATE.channels || []).find(c => c.id === cid);
  if (!src) return;
  const maxNum = (STATE.channels || []).reduce((m, c) => Math.max(m, Number(c.number) || 0), 0);
  const clone = JSON.parse(JSON.stringify(src));
  clone.id = '';
  clone.number = Math.floor(maxNum) + 1;
  clone.name = `Copy of ${src.name}`;
  openEditor(clone);
}

async function copyChannelPreset() {
  const p = collectEditorPayload();
  const selName = document.getElementById('edPresetSelect')?.value || 'default';
  const suggested = selName === 'default' ? (p.name || 'default') : selName;
  const rawName = prompt('Save preset name (use "default" for default):', suggested);
  if (rawName === null) return;
  const name = (rawName.trim() || 'default').slice(0, 64);
  const preset = { rules: p.rules || {}, filler_mode: p.filler_mode || '' };
  STATE.copiedPreset = preset;
  try { localStorage.setItem('pstvl_rule_preset', JSON.stringify(preset)); } catch (e) {}
  try {
    const res = await fetch(apiUrl('/api/presets'), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, rules: preset.rules, filler_mode: preset.filler_mode })
    }).then(r => r.json());
    if (res && res.ok && res.presets) STATE.savedPresets = res.presets;
  } catch (e) {}
  await loadSavedPresets();
  const edSel = document.getElementById('edPresetSelect');
  if (edSel) edSel.value = name;
  showToast(`Saved preset "${name}".`, 'success');
}

async function pasteChannelPreset() {
  const name = document.getElementById('edPresetSelect')?.value || 'default';
  const preset = await _loadSavedDefaultPreset(name);
  if (!preset || !preset.rules) {
    showToast('No preset saved yet.', 'info');
    return;
  }
  const cur = collectEditorPayload();
  cur.rules = Object.assign({}, preset.rules);
  cur.filler_mode = preset.filler_mode || cur.filler_mode || '';
  openEditor(cur);
  showToast(`Applied preset "${name}" — click Save Channel to keep.`, 'success');
}

async function deleteSelectedPreset() {
  const name = document.getElementById('edPresetSelect')?.value || 'default';
  if (!STATE.savedPresets || !STATE.savedPresets[name]) {
    showToast('No saved preset selected.', 'info');
    return;
  }
  if (!confirm(`Delete preset "${name}"?`)) return;
  try {
    await fetch(apiUrl('/api/presets/' + encodeURIComponent(name)), { method: 'DELETE' });
    delete STATE.savedPresets[name];
    await loadSavedPresets();
    showToast(`Deleted preset "${name}".`, 'success');
  } catch (e) {
    showToast('Failed to delete preset: ' + e.message, 'error');
  }
}

document.addEventListener('keydown', (e) => {
  const tag = (e.target && e.target.tagName || '').toUpperCase();
  const isTyping = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || !!(e.target && e.target.isContentEditable);
  if (e.key === 'Escape') {
    if (document.getElementById('editorModal')?.classList.contains('open')) { closeEditor(true); return; }
    if (document.getElementById('epgDetailModal')?.classList.contains('open')) { closeEpgDetail(); return; }
    document.querySelectorAll('.modal-bg.open').forEach(m => m.classList.remove('open'));
    return;
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
    if (document.getElementById('editorModal')?.classList.contains('open')) {
      e.preventDefault();
      saveEditor();
    }
    return;
  }
  if (e.key === '/' && !isTyping && !e.ctrlKey && !e.metaKey && !e.altKey) {
    const sb = document.getElementById('searchBox');
    if (sb && document.getElementById('pane-channels')?.classList.contains('active')) {
      e.preventDefault();
      sb.focus();
      sb.select();
    }
  }
});

async function generateAiPack() {
  const prompt = (document.getElementById('aiPromptInput')?.value || '').trim();
  const box = document.getElementById('aiPackBox');
  if (!prompt || !box) return;
  box.style.display = 'block';
  box.innerHTML = '<span style="color:var(--muted);font-size:0.82rem">Generating 3-channel pack...</span>';
  try {
    const res = await fetch(apiUrl('/api/ai/pack'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ prompt, count: 3 })
    }).then(r => r.json());
    if (!res.ok || !(res.channels || []).length) {
      box.innerHTML = `<span style="color:#ff9f96">${escHtml(res.error || 'Could not generate channel pack.')}</span>`;
      return;
    }
    STATE.aiPackChannels = res.channels;
    const listHtml = res.channels.map(c => `<li><b>${escHtml(c.name)}</b> (${escHtml((c.groups || []).join(', '))})</li>`).join('');
    box.innerHTML = `<div style="margin-bottom:4px"><b>Generated ${res.channels.length} channels${res.used_local_fallback ? ' (local fallback)' : ''}:</b><ul style="margin:6px 0">${listHtml}</ul><small style="color:var(--muted)">Click <b>Add All ${res.channels.length} Channels</b> below to add them.</small></div>`;
    updateUnifiedMakeChannelBtn();
  } catch (e) {
    box.innerHTML = `<span style="color:#ff9f96">Pack generation failed: ${escHtml(e.message)}</span>`;
  }
}

async function saveAiPack() {
  const list = STATE.aiPackChannels || [];
  if (!list.length) return;
  let nextNum = (STATE.channels || []).reduce((m, c) => Math.max(m, Number(c.number) || 0), 0);
  const upserts = list.map((ch, idx) => Object.assign({}, ch, { id: ch.id || ('ptv_ai_' + Date.now() + '_' + idx), number: Math.floor(nextNum) + idx + 1, enabled: true }));
  const res = await fetch(apiUrl('/api/channels/batch'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ upserts, deletes: [] })
  }).then(r => r.json());
  if (res.ok) {
    showToast(`Added ${upserts.length} channels from AI pack!`, 'success');
    STATE.aiPackChannels = [];
    closeAiBuilder();
    loadAll();
  }
}

async function ensureLibraryCatalog(force = false) {
  if (!force && STATE.libLoaded && Array.isArray(STATE.libGroups)) return;
  try {
    const qs = STATE.rawMusicGenres ? '?raw_music_genres=1' : '';
    const lib = await fetch(apiUrl('/api/library' + qs)).then(r => r.json());
    STATE.rawMusicGenresCount = lib.raw_music_genres_count || (lib.music_genres || []).length;
    STATE.libStudios = Array.isArray(lib.studios) && lib.studios.length
      ? lib.studios
      : (lib.networks || []).map(n => n.name).filter(Boolean);
    const _gSet = new Set(['Action', 'Adventure', 'Animation', 'Comedy', 'Crime', 'Documentary', 'Drama', 'Family', 'Fantasy', 'Holiday', 'Horror', 'Music', 'Mystery', 'Romance', 'Sci-Fi', 'Thriller', 'Western']);
    for (const it of [...(lib.movie_genres || []), ...(lib.tv_genres || [])]) {
      const gn = String(it.label || it.name || '').trim();
      if (gn) _gSet.add(gn);
    }
    STATE.libGenres = Array.from(_gSet).sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' }));
    if (document.getElementById('editorModal')?.classList.contains('open')) {
      setMsFieldValue('incG', document.getElementById('edIncGenres')?.value || '');
      setMsFieldValue('excG', document.getElementById('edExcGenres')?.value || '');
      setMsFieldValue('inc', document.getElementById('edIncStudios')?.value || '');
      setMsFieldValue('exc', document.getElementById('edExcStudios')?.value || '');
    }
    STATE.libGroups = [
      { label: 'Smart Playlists (.xsp)', items: lib.playlists || [] },
      { label: 'TV Networks', items: lib.networks || [] },
      { label: 'TV Shows (24/7)', items: lib.shows || [] },
      { label: 'Decades', items: lib.decades || [] },
      { label: 'Movie Genres', items: lib.movie_genres || [] },
      { label: 'TV Genres', items: lib.tv_genres || [] },
      { label: 'Music Genres (Radio)', items: lib.music_genres || [], isMusicGenres: true },
      { label: 'Media Sources (Folders)', items: lib.media_sources || [] },
      { label: 'Add-ons (Folders)', items: lib.addons || [] },
    ].filter(g => g.items.length > 0);
    STATE.libLoaded = true;
    renderQuickLibTree(document.getElementById('edQuickLibSearch')?.value || '');
  } catch (e) {}
}

function toggleRawMusicGenres() {
  STATE.rawMusicGenres = !STATE.rawMusicGenres;
  ensureLibraryCatalog(true);
}

function renderQuickLibTree(query) {
  const tree = document.getElementById('edQuickLibTree');
  if (!tree) return;
  const q = (query || '').trim().toLowerCase();
  tree.innerHTML = '';
  const groups = STATE.libGroups || [];
  let totalShown = 0;
  for (const grp of groups) {
    const matched = q ? grp.items.filter(it => (it.label || it.name || '').toLowerCase().includes(q)) : grp.items;
    if (!matched.length) continue;
    totalShown += matched.length;
    const det = document.createElement('details');
    det.className = 'lib-grp';
    if (q) det.open = true;
    const sum = document.createElement('summary');
    sum.innerHTML = `<span>${escHtml(grp.label)}</span><span class="cnt">${matched.length}</span>`;
    det.appendChild(sum);
    const wrap = document.createElement('div');
    wrap.className = 'lib-items';
    if (grp.isMusicGenres && (STATE.rawMusicGenresCount > grp.items.length || STATE.rawMusicGenres)) {
      const tog = document.createElement('button');
      tog.type = 'button';
      tog.className = 'sec';
      tog.style.cssText = 'font-size:0.72rem;padding:2px 8px;margin-bottom:4px';
      tog.textContent = STATE.rawMusicGenres
        ? 'Switch back to prime categories'
        : `Show all ${STATE.rawMusicGenresCount} raw genres`;
      tog.onclick = () => toggleRawMusicGenres();
      wrap.appendChild(tog);
    }
    for (const it of matched) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lib-item';
      btn.textContent = (it.browsable ? '📁 ' : '') + (it.label || it.name);
      btn.onclick = () => it.browsable ? browsePluginDir(it.path, it.name || it.label, it.media || 'video', true) : applyQuickLib(it);
      wrap.appendChild(btn);
    }
    det.appendChild(wrap);
    tree.appendChild(det);
  }
  if (!totalShown) {
    tree.innerHTML = '<span style="color:var(--muted);font-size:0.8rem">No matching sources found.</span>';
  }
}

async function browsePluginDir(dirPath, label, media = 'video', resetStack = false) {
  const tree = document.getElementById('edQuickLibTree');
  if (!tree) return;
  if (resetStack || !STATE.browseStack) STATE.browseStack = [];
  if (resetStack || !STATE.browseStack.length || STATE.browseStack[STATE.browseStack.length - 1].path !== dirPath) {
    STATE.browseStack.push({ path: dirPath, label: label || dirPath, media });
  }
  tree.innerHTML = '<span style="color:var(--muted);font-size:0.8rem">Loading directory...</span>';
  try {
    const res = await fetch(apiUrl(`/api/browse?path=${encodeURIComponent(dirPath)}&media=${encodeURIComponent(media)}`)).then(r => r.json());
    const dirs = res.dirs || [];
    const files = res.files || [];
    tree.innerHTML = '';

    const nav = document.createElement('div');
    nav.style.cssText = 'display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-bottom:8px;padding-bottom:6px;border-bottom:1px solid rgba(255,255,255,0.1)';
    const backBtn = document.createElement('button');
    backBtn.type = 'button';
    backBtn.className = 'sec';
    backBtn.style.padding = '4px 9px';
    backBtn.textContent = STATE.browseStack.length > 1 ? '← Up' : '← Categories';
    backBtn.onclick = () => {
      STATE.browseStack.pop();
      if (!STATE.browseStack.length) {
        renderQuickLibTree(document.getElementById('edQuickFilter')?.value || '');
      } else {
        const prev = STATE.browseStack.pop();
        browsePluginDir(prev.path, prev.label, prev.media, false);
      }
    };
    nav.appendChild(backBtn);

    if (STATE.browseStack.length > 1 || files.length || !dirPath.startsWith('plugin://')) {
      const selBtn = document.createElement('button');
      selBtn.type = 'button';
      selBtn.style.padding = '4px 9px';
      selBtn.textContent = '+ Select This Folder';
      selBtn.onclick = () => applyQuickLib({
        path: dirPath,
        name: label,
        source_type: dirPath.startsWith('plugin://') ? 'plugin' : 'library',
        groups: [media === 'music' ? 'Music' : 'TV Shows'],
        radio: media === 'music',
      });
      nav.appendChild(selBtn);
    }

    const crumb = document.createElement('span');
    crumb.style.cssText = 'color:var(--muted);font-size:0.76rem;font-family:monospace;word-break:break-all';
    crumb.textContent = dirPath;
    nav.appendChild(crumb);
    tree.appendChild(nav);

    const wrap = document.createElement('div');
    wrap.className = 'lib-items';
    for (const d of dirs) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lib-item';
      btn.textContent = '📁 ' + d.label;
      btn.onclick = () => browsePluginDir(d.file, d.label, media, false);
      wrap.appendChild(btn);
    }
    if (files.length) {
      const info = document.createElement('span');
      info.style.cssText = 'color:var(--muted);font-size:0.78rem;padding:2px 4px';
      info.textContent = `${files.length} media item(s) in this folder — click "+ Select This Folder" above to use it.`;
      wrap.appendChild(info);
    }
    if (!dirs.length && !files.length) {
      wrap.innerHTML = '<span style="color:#f5b041;font-size:0.8rem">No reachable media found in this folder. Choosing an empty folder will produce no programmes in the EPG — please pick another path.</span>';
    }
    tree.appendChild(wrap);
  } catch (e) {
    tree.innerHTML = '<span style="color:var(--red);font-size:0.8rem">Failed to browse directory.</span>';
  }
}

function renderPathTags() {
  const box = document.getElementById('edPathTags');
  if (!box) return;
  const paths = STATE.edPaths || [];
  box.innerHTML = '';
  if (!paths.length) {
    box.innerHTML = '<span style="color:var(--muted);font-size:0.8rem">No sources yet — click + Library Picker or add a path below.</span>';
    return;
  }
  paths.forEach((p, idx) => {
    const tag = document.createElement('span');
    tag.className = 'path-tag';
    tag.title = p;
    const num = document.createElement('span');
    num.className = 'tag-num';
    num.textContent = `${idx + 1}.`;
    const txt = document.createElement('span');
    txt.className = 'tag-txt';
    txt.textContent = p;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'tag-x';
    btn.textContent = '×';
    btn.title = 'Remove path';
    btn.onclick = () => removePathTag(idx);
    tag.appendChild(num);
    tag.appendChild(txt);
    tag.appendChild(btn);
    box.appendChild(tag);
  });
  syncAutoSourceType();
}

function detectSourceType(paths) {
  const list = (paths || []).map(p => String(p || '').trim().toLowerCase()).filter(Boolean);
  if (list.some(p => p.startsWith('trakt://') || p.startsWith('https://trakt.tv/') || p.startsWith('mdblist://') || p.includes('mdblist.com/'))) return 'trakt';
  if (list.some(p => p.includes('?xsp='))) return 'predefined';
  if (list.some(p => p.endsWith('.xsp'))) return 'xsp';
  if (list.some(p => p.startsWith('plugin://'))) return 'plugin';
  if (list.some(p => p.startsWith('upnp://'))) return 'upnp';
  if (list.some(p => /^(https?|rtmp|udp|rtp):\\/\\//.test(p))) return 'iptv';
  if (list.some(p => /\\.(m3u|m3u8|pls|cue|strm)$/.test(p))) return 'playlist';
  return 'library';
}

function syncAutoSourceType(explicitType) {
  const tp = explicitType || detectSourceType(STATE.edPaths);
  const el = document.getElementById('edType');
  if (el) el.value = tp;
  const badge = document.getElementById('edAutoTypeBadge');
  if (badge) badge.textContent = 'Auto: ' + (SRC_LABELS[tp] || tp);
}

function addPathTag(p) {
  const clean = (p || '').trim();
  if (!clean) return;
  if (!STATE.edPaths) STATE.edPaths = [];
  if (!STATE.edPaths.includes(clean)) {
    STATE.edPaths.push(clean);
  }
  renderPathTags();
  scheduleRulePreview();
}

function removePathTag(idx) {
  if (!STATE.edPaths) return;
  STATE.edPaths.splice(idx, 1);
  renderPathTags();
  scheduleRulePreview();
}

async function verifySourcePath(path, sourceType) {
  const warnEl = document.getElementById('edSourceWarn');
  if (!warnEl || !path) return;
  try {
    const res = await fetch(apiUrl('/api/check-source'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path, source_type: sourceType || 'library' })
    }).then(r => r.json());
    if (res && res.reachable === false) {
      warnEl.textContent = `Warning: No reachable media was found in "${path}". Programmes from this path will not appear in the EPG unless media is added or you choose another path.`;
      warnEl.style.display = 'block';
    } else {
      warnEl.style.display = 'none';
    }
  } catch (e) {
    warnEl.style.display = 'none';
  }
}

function toggleQuickLibPicker(forceOpen) {
  const wrap = document.getElementById('quickLibWrap');
  if (!wrap) return;
  const show = (typeof forceOpen === 'boolean') ? forceOpen : (wrap.style.display === 'none');
  wrap.style.display = show ? 'block' : 'none';
  if (show) {
    ensureLibraryCatalog();
    document.getElementById('edQuickFilter')?.focus();
  }
}

const _XSP_FIELDS_BY_TYPE = {
  movies: [['genre', 'Genre'], ['studio', 'Studio'], ['year', 'Year'], ['mpaa', 'MPAA Rating'], ['tag', 'Tag'], ['set', 'Movie Set'], ['country', 'Country'], ['director', 'Director'], ['title', 'Title'], ['plot', 'Plot'], ['playcount', 'Play Count'], ['rating', 'Rating']],
  tvshows: [['genre', 'Genre'], ['studio', 'Network / Studio'], ['year', 'Year'], ['mpaa', 'TV Rating'], ['tag', 'Tag'], ['title', 'Title'], ['plot', 'Plot'], ['playcount', 'Play Count'], ['rating', 'Rating']],
  episodes: [['tvshow', 'TV Show'], ['genre', 'Genre'], ['studio', 'Network / Studio'], ['year', 'Year'], ['mpaa', 'TV Rating'], ['tag', 'Tag'], ['title', 'Episode Title'], ['plot', 'Plot'], ['playcount', 'Play Count']],
  songs: [['genre', 'Genre'], ['artist', 'Artist'], ['album', 'Album'], ['year', 'Year'], ['title', 'Track Title'], ['playcount', 'Play Count']],
};
const _XSP_FACETS_CACHE = {};

async function ensureXspFacets(mediaType) {
  const mt = mediaType || 'movies';
  if (_XSP_FACETS_CACHE[mt]) return _XSP_FACETS_CACHE[mt];
  try {
    const res = await fetch(apiUrl('/api/xsp/facets?type=' + encodeURIComponent(mt))).then(r => r.json());
    _XSP_FACETS_CACHE[mt] = (res && res.facets) || {};
  } catch (e) {
    _XSP_FACETS_CACHE[mt] = {};
  }
  return _XSP_FACETS_CACHE[mt];
}

function toggleXspBuilder(forceOpen) {
  const wrap = document.getElementById('xspBuilderWrap');
  if (!wrap) return;
  const show = (typeof forceOpen === 'boolean') ? forceOpen : (wrap.style.display === 'none');
  wrap.style.display = show ? 'block' : 'none';
  if (show) {
    onXspTypeChange();
  }
}

async function onXspTypeChange() {
  const mt = document.getElementById('xspType')?.value || 'movies';
  await ensureXspFacets(mt);
  const rows = document.getElementById('xspRuleRows');
  if (rows && !rows.children.length) {
    addXspRuleRow();
  } else {
    Array.from(rows?.children || []).forEach(r => refreshXspRowFields(r, mt));
  }
}

const _XSP_NUMERIC_FIELDS = new Set(['year', 'rating', 'playcount']);

function refreshXspRowFields(row, mt) {
  const fSel = row.querySelector('.xsp-f');
  const prevF = fSel.value;
  const fields = _XSP_FIELDS_BY_TYPE[mt] || _XSP_FIELDS_BY_TYPE.movies;
  fSel.innerHTML = fields.map(([v, l]) => `<option value="${v}">${l}</option>`).join('');
  if (fields.some(([v]) => v === prevF)) fSel.value = prevF;
  refreshXspRowValues(row, mt);
}

function updateXspRowLabel(row) {
  const hid = row.querySelector('.xsp-v');
  const lbl = row.querySelector('.xsp-lbl');
  if (!hid || !lbl) return;
  const vals = (hid.value || '').split(',').map(s => s.trim()).filter(Boolean);
  lbl.textContent = vals.length === 0 ? 'Select value(s)...' : (vals.length <= 2 ? vals.join(', ') : `${vals.length} selected`);
}

function syncXspRowChecks(row) {
  const menu = row.querySelector('.ms-menu');
  const hid = row.querySelector('.xsp-v');
  if (!menu || !hid) return;
  const checked = Array.from(menu.querySelectorAll('input[type=checkbox]:checked')).map(c => c.value);
  const custom = (menu.querySelector('.xsp-custom-inp')?.value || '').trim();
  const customParts = custom ? custom.split(',').map(s => s.trim()).filter(Boolean) : [];
  const merged = Array.from(new Set([...checked, ...customParts]));
  hid.value = merged.join(', ');
  updateXspRowLabel(row);
}

function filterXspRowMenu(row, query) {
  const q = (query || '').trim().toLowerCase();
  row.querySelectorAll('.ms-menu label.st-opt').forEach(el => {
    el.style.display = (!q || (el.textContent || '').toLowerCase().includes(q)) ? 'flex' : 'none';
  });
}

function refreshXspRowValues(row, mt) {
  const field = row.querySelector('.xsp-f')?.value || 'genre';
  const opSel = row.querySelector('.xsp-op');
  if (opSel) {
    const prevOp = opSel.value;
    const ops = _XSP_NUMERIC_FIELDS.has(field)
      ? [['is', 'is'], ['isnot', 'is not'], ['greaterthan', 'greater than'], ['lessthan', 'less than']]
      : [['is', 'is'], ['isnot', 'is not'], ['contains', 'contains'], ['doesnotcontain', 'does not contain']];
    opSel.innerHTML = ops.map(([v, l]) => `<option value="${v}">${l}</option>`).join('');
    if (ops.some(([v]) => v === prevOp)) opSel.value = prevOp;
  }
  const menu = row.querySelector('.ms-menu');
  const hid = row.querySelector('.xsp-v');
  if (!menu || !hid) return;
  const prevVals = (hid.value || '').split(',').map(s => s.trim()).filter(Boolean);
  const vals = ((_XSP_FACETS_CACHE[mt] && _XSP_FACETS_CACHE[mt][field]) || []).slice(0, 300);
  const valSet = new Set(vals.map(v => String(v).toLowerCase()));
  const keptChecked = prevVals.filter(v => valSet.has(v.toLowerCase()));
  const customOnly = prevVals.filter(v => !valSet.has(v.toLowerCase()));
  const wantedLow = new Set(keptChecked.map(v => v.toLowerCase()));

  menu.innerHTML = '';
  if (vals.length) {
    const srch = document.createElement('input');
    srch.type = 'text';
    srch.placeholder = `Filter ${field}...`;
    srch.style.cssText = 'font-size:0.78rem;padding:4px 7px;margin-bottom:4px';
    srch.oninput = () => filterXspRowMenu(row, srch.value);
    menu.appendChild(srch);
    for (const v of vals) {
      const sv = String(v);
      const lbl = document.createElement('label');
      lbl.className = 'st-opt';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.value = sv;
      cb.checked = wantedLow.has(sv.toLowerCase());
      cb.onchange = () => syncXspRowChecks(row);
      lbl.appendChild(cb);
      lbl.appendChild(document.createTextNode(' ' + sv));
      menu.appendChild(lbl);
    }
  }
  const cust = document.createElement('input');
  cust.type = 'text';
  cust.className = 'xsp-custom-inp';
  cust.placeholder = vals.length ? 'Or custom value (comma-sep)...' : `Enter ${field} value...`;
  cust.value = customOnly.join(', ');
  cust.style.cssText = 'font-size:0.78rem;padding:4px 7px;margin-top:4px';
  cust.oninput = () => syncXspRowChecks(row);
  menu.appendChild(cust);
  syncXspRowChecks(row);
}

let _xspRowSeq = 0;
function addXspRuleRow() {
  const rows = document.getElementById('xspRuleRows');
  if (!rows) return;
  const mt = document.getElementById('xspType')?.value || 'movies';
  const id = ++_xspRowSeq;
  const row = document.createElement('div');
  row.style.cssText = 'display:flex;gap:6px;flex-wrap:wrap;align-items:center';
  row.innerHTML = `<select class="xsp-f" style="min-width:130px" onchange="refreshXspRowValues(this.parentElement, document.getElementById('xspType').value)"></select>` +
    `<select class="xsp-op" style="min-width:125px"></select>` +
    `<div class="ms-drop" style="flex:1;min-width:180px">` +
      `<input type="hidden" class="xsp-v" value="" />` +
      `<button type="button" class="ms-btn" onclick="toggleMsMenu('xspMenu_${id}', event)"><span class="xsp-lbl">Select value(s)...</span><span>&#9662;</span></button>` +
      `<div class="ms-menu" id="xspMenu_${id}" onclick="event.stopPropagation()"></div>` +
    `</div>` +
    `<button type="button" class="sec" style="padding:3px 8px" onclick="this.parentElement.remove()" title="Remove rule">×</button>`;
  rows.appendChild(row);
  refreshXspRowFields(row, mt);
}

async function buildOrPreviewXsp(previewOnly) {
  const mt = document.getElementById('xspType')?.value || 'movies';
  const out = document.getElementById('xspPreviewOut');
  const rules = Array.from(document.querySelectorAll('#xspRuleRows > div')).map(row => ({
    field: row.querySelector('.xsp-f')?.value || '',
    operator: row.querySelector('.xsp-op')?.value || 'is',
    value: (row.querySelector('.xsp-v')?.value || '').trim(),
  })).filter(r => r.field && r.value);
  const payload = {
    type: mt,
    match: document.getElementById('xspMatch')?.value || 'and',
    order_method: document.getElementById('xspOrderMethod')?.value || 'random',
    order_dir: document.getElementById('xspOrderDir')?.value || 'ascending',
    limit: parseInt(document.getElementById('xspLimit')?.value || '0', 10) || 0,
    rules,
    preview: !!previewOnly,
  };
  if (previewOnly && out) setInlineBusy(out, 'Checking Kodi matches');
  const res = await fetch(apiUrl('/api/xsp/build'), {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  }).then(r => r.json());
  if (previewOnly && out) {
    clearInlineBusy(out, res.ok ? `Matched ${res.count || 0} item(s): ${(res.sample || []).join(' | ') || 'none'}` : (res.error || 'Preview failed'));
    return;
  }
  if (res && res.ok && res.path) {
    if (!STATE.edPaths.includes(res.path)) STATE.edPaths.push(res.path);
    syncAutoSourceType('predefined');
    renderPathTags();
    scheduleRulePreview();
    if (res.radio && document.getElementById('edRadio')) document.getElementById('edRadio').checked = true;
    showToast('Added Dynamic XSP filter to channel paths.', 'success');
  }
}

const TAG_FIELDS = {
  groups: { box: 'edGroupTags', hid: 'edGroups', inp: 'edGroupInput', empty: 'No groups yet', preview: false },
  kwInc:  { box: 'edKeywordTags', hid: 'edKeyword', inp: 'edKeywordInput', empty: 'Any keyword', preview: true },
  kwExc:  { box: 'edKwExcludeTags', hid: 'edKwExclude', inp: 'edKwExcludeInput', empty: 'None excluded', preview: true },
};
STATE.tagValues = {};

function renderTagField(key) {
  const cfg = TAG_FIELDS[key];
  if (!cfg) return;
  const list = (STATE.tagValues[key] || []).filter(Boolean);
  const hid = document.getElementById(cfg.hid);
  if (hid) hid.value = list.join(', ');
  const box = document.getElementById(cfg.box);
  if (!box) return;
  box.innerHTML = '';
  if (!list.length) {
    box.innerHTML = `<span style="color:var(--muted);font-size:0.78rem">${cfg.empty}</span>`;
    return;
  }
  list.forEach((val, idx) => {
    const tag = document.createElement('span');
    tag.className = 'tag';
    const txt = document.createElement('span');
    txt.textContent = val;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = '×';
    btn.title = 'Remove';
    btn.onclick = () => {
      STATE.tagValues[key].splice(idx, 1);
      renderTagField(key);
      if (cfg.preview) scheduleRulePreview();
    };
    tag.appendChild(txt);
    tag.appendChild(btn);
    box.appendChild(tag);
  });
}

function setTagField(key, rawOrList) {
  const items = Array.isArray(rawOrList) ? rawOrList : String(rawOrList || '').split(',');
  const out = [];
  for (const x of items) {
    const c = String(x || '').trim();
    if (c && !out.some(v => v.toLowerCase() === c.toLowerCase())) out.push(c);
  }
  STATE.tagValues[key] = out;
  renderTagField(key);
}

function addTagField(key, raw) {
  const cfg = TAG_FIELDS[key];
  if (!cfg) return;
  const inp = document.getElementById(cfg.inp);
  const src = (raw !== undefined) ? String(raw) : (inp ? inp.value : '');
  const parts = src.split(',').map(s => s.trim()).filter(Boolean);
  if (!STATE.tagValues[key]) STATE.tagValues[key] = [];
  for (const p of parts) {
    if (!STATE.tagValues[key].some(v => v.toLowerCase() === p.toLowerCase())) {
      STATE.tagValues[key].push(p);
    }
  }
  if (inp && raw === undefined) inp.value = '';
  renderTagField(key);
  if (cfg.preview) scheduleRulePreview();
}

function populateGroupDatalist() {
  const dl = document.getElementById('edGroupOpts');
  if (dl) {
    const presets = new Set(['Movies', 'TV Shows', 'Comedy', 'Sci-Fi', 'Action', 'Drama', 'Kids', 'Family', 'Music', 'News', 'Sports', 'Holiday', 'Favorites', 'Custom']);
    for (const c of (STATE.channels || [])) {
      for (const g of (c.groups || [])) { if (g) presets.add(String(g).trim()); }
    }
    dl.innerHTML = [...presets].sort().map(g => `<option value="${escHtml(g)}"></option>`).join('');
  }
}

function initActiveHourSelects() {
  const sEl = document.getElementById('edStartHour');
  const eEl = document.getElementById('edEndHour');
  if (!sEl || !eEl || sEl.options.length > 0) return;
  const fmtHr = h => h === 0 ? '12:00 AM' : (h < 12 ? `${h}:00 AM` : (h === 12 ? '12:00 PM' : `${h - 12}:00 PM`));
  sEl.innerHTML = '<option value="">24/7 (Any)</option>' + Array.from({length: 24}, (_, h) => `<option value="${h}">${fmtHr(h)}</option>`).join('');
  eEl.innerHTML = '<option value="">End Time</option>' + Array.from({length: 24}, (_, h) => `<option value="${h}">${fmtHr(h)}</option>`).join('');
}

function syncActiveHours() {
  const s = document.getElementById('edStartHour')?.value ?? '';
  const e = document.getElementById('edEndHour')?.value ?? '';
  const hid = document.getElementById('edActiveHours');
  if (!hid) return;
  if (s === '') {
    hid.value = '';
    const eEl = document.getElementById('edEndHour');
    if (eEl) eEl.value = '';
  } else {
    const endVal = (e === '') ? '23' : e;
    if (e === '') document.getElementById('edEndHour').value = endVal;
    hid.value = `${s}-${endVal}`;
  }
}

function setActiveHoursUI(raw) {
  initActiveHourSelects();
  const sEl = document.getElementById('edStartHour');
  const eEl = document.getElementById('edEndHour');
  const hid = document.getElementById('edActiveHours');
  const m = String(raw || '').trim().match(/^(\\d{1,2})\\s*[-–]\\s*(\\d{1,2})$/);
  if (m && sEl && eEl) {
    sEl.value = String(parseInt(m[1], 10) % 24);
    eEl.value = String(parseInt(m[2], 10) % 24);
    if (hid) hid.value = `${sEl.value}-${eEl.value}`;
  } else {
    if (sEl) sEl.value = '';
    if (eEl) eEl.value = '';
    if (hid) hid.value = '';
  }
}

function syncActiveDays() {
  const box = document.getElementById('edDaysChecks');
  const hid = document.getElementById('edDaysOfWeek');
  if (!box || !hid) return;
  const vals = Array.from(box.querySelectorAll('input[type=checkbox]:checked')).map(cb => cb.value);
  hid.value = vals.join(', ');
}

function setActiveDaysUI(raw) {
  const box = document.getElementById('edDaysChecks');
  const hid = document.getElementById('edDaysOfWeek');
  if (!box || !hid) return;
  const parts = Array.isArray(raw) ? raw : String(raw || '').split(',');
  const wanted = new Set(parts.map(s => String(s || '').trim().toLowerCase().slice(0, 3)).filter(Boolean));
  box.querySelectorAll('input[type=checkbox]').forEach(cb => {
    cb.checked = wanted.has(cb.value);
  });
  syncActiveDays();
}

function applyQuickLib(it) {
  if (!it) return;
  if (typeof it === 'string') it = JSON.parse(it);
  addPathTag(it.path);
  if (!document.getElementById('edName').value) document.getElementById('edName').value = it.name;
  syncAutoSourceType(it.source_type);
  if (it.groups) setTagField('groups', it.groups);
  if (it.order) document.getElementById('edOrder').value = it.order;
  if (it.radio) document.getElementById('edRadio').checked = true;
  verifySourcePath(it.path, it.source_type);
}

function nextAvailableChannelNumber() {
  const used = new Set((STATE.channels || []).map(c => Math.floor(Number(c.number) || 0)).filter(n => n > 0));
  let n = 1;
  while (used.has(n)) n += 1;
  return n;
}

let _overlayOptionsCache = null;
let _vigShowingNight = false;

async function ensureOverlayVignetteOptions(force = false, addonsStr = null) {
  if (_overlayOptionsCache && _overlayOptionsCache.length && !force && addonsStr === null) return _overlayOptionsCache;
  try {
    const q = addonsStr !== null ? ('?addons=' + encodeURIComponent(addonsStr)) : '';
    const res = await fetch(apiUrl('/api/overlay-options' + q)).then(r => r.json());
    _overlayOptionsCache = res.options || [];
  } catch (e) {
    _overlayOptionsCache = [];
  }
  return _overlayOptionsCache;
}

function populateVignetteSelect(el, selectedVal) {
  if (!el) return;
  const builtins = [
    ['', 'Off'],
    ['scanlines', 'CRT Scanlines'],
    ['vignette', 'Screen Vignette'],
    ['mst3k', 'MST3K Silhouette'],
  ];
  const opts = _overlayOptionsCache || [];
  let html = builtins.map(([v, l]) => `<option value="${escHtml(v)}">${escHtml(l)}</option>`).join('');
  if (opts.length) {
    html += '<optgroup label="Overlay Resource Packs">';
    for (const o of opts) {
      html += `<option value="${escHtml(o.value)}">${escHtml(o.label)}</option>`;
    }
    html += '</optgroup>';
  }
  html += '<option value="custom">Custom Image...</option>';
  el.innerHTML = html;
  const customInput = document.getElementById(el.id === 'set_Default_Overlay' ? 'set_Default_Overlay_Custom' : 'edVignetteCustom');
  const rawVal = (selectedVal || '').trim();
  const normVal = rawVal.toLowerCase() === 'off' ? '' : rawVal;
  el.value = normVal;
  if (normVal && el.value !== normVal) {
    el.value = 'custom';
    if (customInput) customInput.value = normVal;
  } else if (customInput && el.value !== 'custom') {
    customInput.value = '';
  }
  toggleCustomOverlayInputs();
}

function isValidKodiImagePath(val) {
  const clean = (val || '').trim().split('?')[0].split('#')[0];
  return /[.](png|jpe?g|gif|webp|bmp|tga|tiff?)$/i.test(clean);
}

function customImagePreviewUrl(val) {
  const s = (val || '').trim();
  if (!s) return '';
  if (/^https?:/i.test(s) || s.startsWith('/')) return s;
  return apiUrl('/api/custom-image-preview?path=' + encodeURIComponent(s));
}

function toggleCustomOverlayInputs() {
  const pairs = [
    ['set_Default_Overlay', 'set_Default_Overlay_CustomWrap', 'custom'],
    ['set_Overlay_Idle_BG', 'set_Overlay_Idle_BG_CustomWrap', 'custom'],
    ['edVignette', 'edVignetteCustomWrap', 'custom'],
    ['edOverlayIdleBg', 'edOverlayIdleBgCustomWrap', 'custom'],
  ];
  for (const [selId, wrapId, matchVal] of pairs) {
    const sel = document.getElementById(selId);
    const wrap = document.getElementById(wrapId);
    if (sel && wrap) wrap.style.display = (sel.value === matchVal) ? 'flex' : 'none';
  }
}

async function uploadCustomOverlayImage(fileInput, targetInputId, onDone) {
  const file = fileInput && fileInput.files && fileInput.files[0];
  if (!file) return;
  if (!isValidKodiImagePath(file.name)) {
    showToast('Unsupported image format. Use PNG, JPG, GIF, WEBP, BMP, TGA, or TIFF.', 'error');
    fileInput.value = '';
    return;
  }
  try {
    const dataUrl = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ''));
      reader.onerror = () => reject(new Error('read_failed'));
      reader.readAsDataURL(file);
    });
    const b64 = dataUrl.includes(',') ? dataUrl.split(',', 2)[1] : dataUrl;
    const res = await fetch(apiUrl('/api/upload-custom-image'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename: file.name, data_b64: b64 }),
    }).then(r => r.json());
    if (res && res.ok && res.path) {
      const target = document.getElementById(targetInputId);
      if (target) target.value = res.path;
      showToast('Uploaded custom image: ' + file.name, 'success');
      if (typeof onDone === 'function') onDone();
    } else {
      showToast((res && res.error) || 'Failed to upload custom image.', 'error');
    }
  } catch (e) {
    showToast('Failed to upload custom image.', 'error');
  } finally {
    fileInput.value = '';
  }
}

function populateVignetteDropdown(selectedVal) {
  populateVignetteSelect(document.getElementById('edVignette'), selectedVal);
}

function toggleVignetteNight(ev, target = 'editor') {
  if (ev) { ev.preventDefault(); ev.stopPropagation(); }
  _vigShowingNight = !_vigShowingNight;
  if (target === 'default') updateDefaultOverlayPreview(true);
  else updateVignettePreview(true);
}

function _renderOverlayPreview(selId, customId, boxId, idleMode, idleCustomPath, keepNightState = false, target = 'editor') {
  const el = document.getElementById(selId);
  const box = document.getElementById(boxId);
  if (!el || !box) return;
  if (!keepNightState) _vigShowingNight = false;
  const raw = el.value || '';
  const v = raw.toLowerCase();
  const builtins = {
    scanlines: { preview_url: '/media/overlays/scanlines.png', label: 'CRT Scanlines', night_url: '' },
    vignette: { preview_url: '/media/overlays/vignette.png', label: 'Screen Vignette', night_url: '' },
    mst3k: { preview_url: '/media/overlays/MST3K_1.gif?v=2', label: 'MST3K Silhouette', night_url: '' },
  };
  let info = builtins[v];
  if (!info && v === 'custom') {
    const cPath = (document.getElementById(customId) || {}).value || '';
    const cUrl = customImagePreviewUrl(cPath);
    if (cUrl) info = { preview_url: cUrl, label: 'Custom Overlay', night_url: '' };
  }
  if (!info && raw && v !== 'custom') {
    info = (_overlayOptionsCache || []).find(o => o.value === raw);
  }
  if (idleMode === 'static') {
    box.style.background = "#000 url('/media/backgrounds/static.gif') center/cover no-repeat";
  } else if (idleMode === 'green') {
    box.style.background = "#000 url('/media/backgrounds/digital_static.gif') center/cover no-repeat";
  } else if (idleMode === 'custom') {
    const customIdleUrl = customImagePreviewUrl(idleCustomPath || '');
    box.style.background = customIdleUrl
      ? `#000 url('${customIdleUrl.replace(/'/g, '%27')}') center/cover no-repeat`
      : '';
  } else {
    box.style.background = '';
  }
  if (!info) {
    box.className = 'vig-preview off';
    box.innerHTML = '<span class="vig-label">Off (Clean Video)</span>';
    return;
  }
  const hasNight = !!info.night_url;
  const src = (_vigShowingNight && hasNight) ? info.night_url : info.preview_url;
  const modeSuffix = hasNight ? (_vigShowingNight ? ' — Night' : ' — Day') : '';
  const nightBtn = hasNight
    ? `<button type="button" class="vig-night-btn" onclick="toggleVignetteNight(event,'${target}')">${_vigShowingNight ? '🌞 Day' : '🌙 Night'}</button>`
    : '';
  box.className = 'vig-preview';
  box.innerHTML = `<img src="${escHtml(src)}" alt="${escHtml(info.label)}" onerror="retryImg(this,'',true)" /><span class="vig-label">${escHtml(info.label)}${modeSuffix}</span>${nightBtn}`;
}

function updateVignettePreview(keepNightState = false) {
  const chIdle = (document.getElementById('edOverlayIdleBg') || {}).value || '';
  const globalIdle = (document.getElementById('set_Overlay_Idle_BG') || {}).value || 'black';
  const idleMode = (chIdle || globalIdle || 'black').toLowerCase();
  const customIdlePath = (chIdle === 'custom'
    ? (document.getElementById('edOverlayIdleBgCustom') || {}).value
    : (document.getElementById('set_Overlay_Idle_BG_Custom') || {}).value) || '';
  _renderOverlayPreview('edVignette', 'edVignetteCustom', 'edVignettePreview', idleMode, customIdlePath, keepNightState, 'editor');
}

function updateDefaultOverlayPreview(keepNightState = false) {
  const globalIdle = ((document.getElementById('set_Overlay_Idle_BG') || {}).value || 'black').toLowerCase();
  const customIdlePath = (document.getElementById('set_Overlay_Idle_BG_Custom') || {}).value || '';
  _renderOverlayPreview('set_Default_Overlay', 'set_Default_Overlay_Custom', 'set_Default_Overlay_Preview', globalIdle, customIdlePath, keepNightState, 'default');
}
async function openEditor(ch = null, draftWrap = null) {
  await Promise.all([ensureLibraryCatalog(), ensureOverlayVignetteOptions()]);
  const applySrc = draftWrap && draftWrap.payload ? draftWrap.payload : ch;
  document.getElementById('previewBox').style.display = 'none';
  const warnEl = document.getElementById('edSourceWarn');
  if (warnEl) warnEl.style.display = 'none';
  const nextNum = nextAvailableChannelNumber();
  const baseObj = ch ? {
    id: ch.id, name: ch.name || '', number: Number(ch.number || 0),
    groups: ch.groups || [], source_type: ch.source_type || 'library',
    source_paths: ch.source_paths || [], enabled: ch.enabled !== false,
    favorite: !!ch.favorite, catchup: ch.catchup !== false, radio: !!ch.radio,
    rules: ch.rules || {},
  } : null;
  const r = (applySrc && applySrc.rules) || {};
  STATE.editingId = ch ? ch.id : ((applySrc && applySrc.id) || null);
  STATE.previewPage = 0;
  STATE.edPaths = (applySrc && applySrc.source_paths) ? [...applySrc.source_paths] : [];
  document.getElementById('edTitle').textContent = ch ? `Edit Channel ${ch.number}` : 'New Channel';
  document.getElementById('edNum').value = applySrc ? applySrc.number : nextNum;
  document.getElementById('edName').value = applySrc ? applySrc.name : '';
  renderPathTags();
  if (applySrc && applySrc.source_type) syncAutoSourceType(applySrc.source_type);
  toggleQuickLibPicker(!applySrc || !STATE.edPaths.length);
  populateGroupDatalist();
  setTagField('groups', applySrc ? (applySrc.groups || []) : ['Custom']);
  for (const k of Object.keys(TAG_FIELDS)) {
    const inp = document.getElementById(TAG_FIELDS[k].inp);
    if (inp) inp.value = '';
  }
  document.getElementById('edLogo').value = r.logo_override || (applySrc ? (applySrc.logo || '') : '');
  document.getElementById('edOrder').value = r.order || 'default';
  document.getElementById('edGrid').value = String(r.grid_align_min || 0);
  setFillersValue(applySrc ? (applySrc.filler_mode || '') : '');
  document.getElementById('edPin').value = r.pin_lock || '';
  document.getElementById('edEnabled').checked = ch ? ch.enabled !== false : true;
  document.getElementById('edCatchup').checked = ch ? ch.catchup !== false : true;
  document.getElementById('edRadio').checked = ch ? !!ch.radio : false;
  document.getElementById('edFav').checked = ch ? !!ch.favorite : false;
  document.getElementById('edUnwatched').checked = !!r.exclude_watched;
  document.getElementById('edRatingMax').value = r.rating_max || '';
  const vigVal = r.vignette || (r.mst3k ? 'mst3k' : '');
  populateVignetteDropdown(vigVal);
  const edIdleEl = document.getElementById('edOverlayIdleBg');
  if (edIdleEl) edIdleEl.value = r.overlay_idle_bg || '';
  const edIdleCustomEl = document.getElementById('edOverlayIdleBgCustom');
  if (edIdleCustomEl) edIdleCustomEl.value = r.overlay_idle_bg_custom || '';
  toggleCustomOverlayInputs();
  updateVignettePreview();
  setTagField('kwInc', r.keyword_include || '');
  document.getElementById('edSpacing').value = String(r.programme_spacing || 0);
  document.getElementById('edMinDays').value = String(r.min_days || 0);
  document.getElementById('edForceSubs').checked = !!r.force_subtitles;
  document.getElementById('edNoTrakt').checked = !!r.disable_trakt;
  document.getElementById('edRollback').checked = !!r.rollback_watched;
  document.getElementById('edInfoTune').checked = !!r.info_on_change;
  document.getElementById('edSkipIntro').checked = !!r.skip_intro;
  document.getElementById('edCommercialBreak').checked = !!r.commercial_break;
  document.getElementById('edHideCh').checked = !!r.hide_channel;
  document.getElementById('edMediaVod').checked = !!r.media_vod;
  setTagField('kwExc', r.keyword_exclude || '');
  document.getElementById('edMaxItems').value = String(r.max_items || 0);
  document.getElementById('edMinDur').value = String(r.min_duration ? Math.round(r.min_duration / 60) : 0);
  document.getElementById('edMaxDur').value = String(r.max_duration ? Math.round(r.max_duration / 60) : 0);
  document.getElementById('edYearMin').value = r.year_min ? String(r.year_min) : '';
  document.getElementById('edYearMax').value = r.year_max ? String(r.year_max) : '';
  document.getElementById('edStrictAiredYear').checked = !!r.strict_aired_year;
  document.getElementById('edRatingMin').value = r.rating_min ? String(r.rating_min) : '';
  setMsFieldValue('incG', r.include_genres || []);
  setMsFieldValue('excG', r.exclude_genres || []);
  document.getElementById('edPathMode').value = r.path_mode || '';
  togglePathGroupField(r);
  document.getElementById('edPathRepeat').checked = !!r.path_repeat;
  setActiveHoursUI(r.active_hours || '');
  setActiveDaysUI(r.days_of_week || '');
  document.getElementById('edDedup').checked = r.deduplicate !== false;
  document.getElementById('edExclSpecials').checked = !!r.include_specials;
  document.getElementById('edExcl3d').checked = !!r.include_3d;
  document.getElementById('edExclStrm').checked = !!r.include_strms;
  document.getElementById('edExclExtras').checked = !!r.include_extras;
  document.getElementById('edNoOverlay').checked = !!r.disable_overlay;
  document.getElementById('edNoBug').checked = r.show_channel_bug === false;
  if (document.getElementById('edOnlyWatched')) document.getElementById('edOnlyWatched').checked = !!r.only_watched;
  if (document.getElementById('edMinRes')) document.getElementById('edMinRes').value = r.min_resolution || '';
  if (document.getElementById('edMaxRes')) document.getElementById('edMaxRes').value = r.max_resolution || '';
  setStudiosValue('inc', r.include_studios || []);
  setStudiosValue('exc', r.exclude_studios || []);
  if (document.getElementById('edDaypart')) document.getElementById('edDaypart').value = r.daypart || '';
  if (document.getElementById('edGuideLabel')) document.getElementById('edGuideLabel').value = r.guide_label || '';
  if (document.getElementById('edSkipIntroMax')) document.getElementById('edSkipIntroMax').value = String(r.skip_intro_max || 0);
  if (document.getElementById('edExcludeM3u')) document.getElementById('edExcludeM3u').checked = !!r.exclude_from_m3u;
  if (document.getElementById('edExcludeXmltv')) document.getElementById('edExcludeXmltv').checked = !!r.exclude_from_xmltv;
  toggleOrderBlockField(r);
  document.getElementById('edLiveStats').style.display = 'none';
  STATE.edBaseline = baseObj || collectEditorPayload();
  const draftNote = document.getElementById('edDraftNote');
  if (draftNote) {
    if (draftWrap && Array.isArray(draftWrap.changes) && draftWrap.changes.length) {
      draftNote.style.display = 'block';
      draftNote.style.borderColor = 'var(--accent)';
      draftNote.innerHTML = `<b>Restored Unsaved Draft:</b> ${draftWrap.changes.map(escHtml).join(' &middot; ')}. Click <b>Save Channel</b> to apply.`;
    } else {
      draftNote.style.display = 'none';
      draftNote.innerHTML = '';
    }
  }
  const edModal = document.getElementById('editorModal');
  if (edModal && !edModal.dataset.draftWired) {
    edModal.dataset.draftWired = '1';
    edModal.addEventListener('input', scheduleDraftSave);
    edModal.addEventListener('change', scheduleDraftSave);
    edModal.addEventListener('click', (ev) => {
      if (ev.target && ev.target.tagName === 'BUTTON') scheduleDraftSave();
    });
  }
  edModal.classList.add('open');
  if (STATE.edPaths.length) scheduleRulePreview();
}

function togglePathGroupField(rulesObj = null) {
  const pm = (document.getElementById('edPathMode')?.value || '').toLowerCase();
  const wrap = document.getElementById('edPathGroupWrap');
  const inp = document.getElementById('edPathInterleaveCount');
  if (!wrap || !inp) return;
  if (pm === 'interleave' || pm === 'balanced') {
    wrap.style.display = 'flex';
    if (rulesObj) inp.value = String(rulesObj.interleave_count || 1);
  } else {
    wrap.style.display = 'none';
  }
}

let _RULE_PREVIEW_TIMER = null;
function toggleOrderBlockField(rulesObj = null) {
  const ord = document.getElementById('edOrder')?.value || 'default';
  const wrap = document.getElementById('edBlockWrap');
  const lbl = document.getElementById('edBlockLabel');
  const inp = document.getElementById('edBlockCount');
  if (!wrap || !lbl || !inp) return;
  if (ord === 'interleave') {
    wrap.style.display = 'flex';
    lbl.textContent = 'Shows / Items per Interleave Block';
    if (rulesObj) inp.value = String(rulesObj.interleave_count || 2);
    else if (inp.dataset.forOrder !== 'interleave') inp.value = '2';
    inp.dataset.forOrder = 'interleave';
  } else if (ord === 'series_marathon') {
    wrap.style.display = 'flex';
    lbl.textContent = 'Episodes per Marathon Block';
    if (rulesObj) inp.value = String(rulesObj.marathon_count || 4);
    else if (inp.dataset.forOrder !== 'series_marathon') inp.value = '4';
    inp.dataset.forOrder = 'series_marathon';
  } else {
    wrap.style.display = 'none';
    inp.dataset.forOrder = '';
  }
}

let _LIVE_PREVIEW_REQ = 0;

function renderPreviewBox(res) {
  const box = document.getElementById('previewBox');
  if (!box) return;
  box.style.display = 'block';
  const items = res.items || [];
  const curPage = Number(res.page || 0);
  const pageLim = Number(res.page_limit || 25);
  const startIdx = Number(res.offset || 0);
  const nav = `<span style="display:inline-flex;gap:6px;align-items:center"><button type="button" class="sec" style="padding:2px 8px;font-size:0.75rem" ${curPage <= 0 ? 'disabled' : ''} onclick="previewEditor(${curPage - 1})">&#9664; Prev</button><span style="color:var(--muted);font-size:0.76rem">Page ${curPage + 1} (${pageLim}/pg)</span><button type="button" class="sec" style="padding:2px 8px;font-size:0.75rem" ${res.has_next ? '' : 'disabled'} onclick="previewEditor(${curPage + 1})">Next &#9654;</button></span>`;
  const summary = `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap"><span><b>Expected Lineup: ${res.count || 0}</b> of ${res.raw_count || 0} sampled · ~${res.total_duration_min || 0}m total (~${res.avg_duration_min || 0}m avg)</span>${nav}</div>`;
  if (!items.length) {
    box.innerHTML = `<div style="color:#ff9f96">${summary}<br><small>No items matched on this page — check source paths or relax rules.</small></div>`;
    return;
  }
  const rows = items.map((it, idx) => {
    const metaBits = [it.duration_min ? `${it.duration_min}m` : '', it.mpaa || '', it.genre || ''].filter(Boolean).join(' · ');
    const sub = it.subtitle ? ` — <span style="color:var(--muted)">${escHtml(it.subtitle)}</span>` : '';
    const se = it.se ? ` <span class="badge">${escHtml(it.se)}</span>` : '';
    return `<div style="display:flex;justify-content:space-between;gap:8px;padding:4px 0;border-bottom:1px solid rgba(255,255,255,0.08)"><div><b style="color:var(--accent)">${startIdx + idx + 1}.</b> ${escHtml(it.title)}${se}${sub}</div><div style="color:var(--muted);font-size:0.76rem;white-space:nowrap">${escHtml(metaBits)}</div></div>`;
  }).join('');
  box.innerHTML = `<div style="margin-bottom:6px">${summary}</div><div style="max-height:210px;overflow-y:auto">${rows}</div>`;
}

function scheduleRulePreview() {
  if (_RULE_PREVIEW_TIMER) clearTimeout(_RULE_PREVIEW_TIMER);
  _RULE_PREVIEW_TIMER = setTimeout(updateLiveRuleStats, 350);
}

async function updateLiveRuleStats() {
  const el = document.getElementById('edLiveStats');
  const box = document.getElementById('previewBox');
  if (!el || !document.getElementById('editorModal')?.classList.contains('open')) return;
  const p = collectEditorPayload();
  if (!p || !p.source_paths || !p.source_paths.length) {
    el.style.display = 'none';
    if (box) box.style.display = 'none';
    return;
  }
  const reqId = ++_LIVE_PREVIEW_REQ;
  STATE.previewPage = 0;
  p.page = 0;
  el.style.display = 'inline-block';
  el.style.borderColor = 'var(--border)';
  el.style.color = 'var(--muted)';
  setInlineBusy(el, 'Updating live match');
  try {
    const res = await fetch(apiUrl('/api/preview'), {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p)
    }).then(r => r.json());
    if (reqId !== _LIVE_PREVIEW_REQ) return;
    clearInlineBusy(el);
    const ratings = (res.ratings || []).slice(0, 6).join(', ');
    const durSpan = (res.max_dur_m > 0) ? ` · ${res.min_dur_m || 0}-${res.max_dur_m}m` : '';
    const rBit = ratings ? ` · Ratings: ${ratings}` : '';
    el.textContent = `Live Match: ${res.count || 0} / ${res.raw_count || 0} sampled · ~${res.avg_duration_min || 0}m avg${durSpan}${rBit}`;
    if ((res.count || 0) === 0) {
      el.style.borderColor = 'var(--red)';
      el.style.color = '#ff9f96';
    } else {
      el.style.borderColor = 'var(--green)';
      el.style.color = '#d4f7e0';
    }
    renderPreviewBox(res);
  } catch (e) {
    if (reqId !== _LIVE_PREVIEW_REQ) return;
    el.style.display = 'none';
  }
}

function closeEditor(explicitCancel = false) {
  if (explicitCancel) {
    if (document.body.classList.contains('instance-offline')) {
      saveChannelDraftNow();
      showToast('Kodi is offline — unsaved draft kept in browser.', 'info');
    } else {
      clearChannelDraft(STATE.editingId || 'new');
      renderDraftRestoreBanner();
    }
  }
  document.getElementById('editorModal').classList.remove('open');
}

function collectEditorPayload() {
  const num = parseFloat(document.getElementById('edNum').value || '1');
  const rules = {};
  const ord = document.getElementById('edOrder').value;
  if (ord !== 'default') rules.order = ord;
  const grid = parseInt(document.getElementById('edGrid').value || '0', 10);
  if (grid > 0) rules.grid_align_min = grid;
  const pin = document.getElementById('edPin').value.trim();
  if (pin) rules.pin_lock = pin;
  if (document.getElementById('edUnwatched').checked) rules.exclude_watched = true;
  const rmax = document.getElementById('edRatingMax').value;
  if (rmax) rules.rating_max = rmax;
  const vigRaw = document.getElementById('edVignette').value;
  const vig = vigRaw === 'custom' ? ((document.getElementById('edVignetteCustom') || {}).value || '').trim() : vigRaw;
  if (vigRaw === 'custom' && vig && !isValidKodiImagePath(vig)) {
    showToast('Custom overlay must be a valid Kodi image (.png, .jpg, .gif, .webp, .bmp, .tga, .tif).', 'error');
    return;
  }
  if (vig) {
    rules.vignette = vig;
    if (vig === 'mst3k') rules.mst3k = true;
  }
  const idleBg = (document.getElementById('edOverlayIdleBg') || {}).value || '';
  if (idleBg) rules.overlay_idle_bg = idleBg;
  const idleBgCustom = ((document.getElementById('edOverlayIdleBgCustom') || {}).value || '').trim();
  if (idleBg === 'custom' && idleBgCustom) {
    if (!isValidKodiImagePath(idleBgCustom)) {
      showToast('Custom idle background must be a valid Kodi image (.png, .jpg, .gif, .webp, .bmp, .tga, .tif).', 'error');
      return;
    }
    rules.overlay_idle_bg_custom = idleBgCustom;
  }
  const kw = document.getElementById('edKeyword').value.trim();
  if (kw) rules.keyword_include = kw;
  const sp = parseInt(document.getElementById('edSpacing').value || '0', 10);
  if (sp > 0) rules.programme_spacing = sp;
  const md = parseInt(document.getElementById('edMinDays').value || '0', 10);
  if (md > 0) rules.min_days = md;
  if (document.getElementById('edForceSubs').checked) rules.force_subtitles = true;
  if (document.getElementById('edNoTrakt').checked) rules.disable_trakt = true;
  if (document.getElementById('edRollback').checked) rules.rollback_watched = true;
  if (document.getElementById('edInfoTune').checked) rules.info_on_change = true;
  if (document.getElementById('edSkipIntro').checked) rules.skip_intro = true;
  if (document.getElementById('edCommercialBreak').checked) rules.commercial_break = true;
  if (document.getElementById('edHideCh').checked) rules.hide_channel = true;
  if (document.getElementById('edMediaVod').checked) rules.media_vod = true;
  const blk = parseInt(document.getElementById('edBlockCount')?.value || '0', 10);
  if (ord === 'interleave' && blk > 0) rules.interleave_count = blk;
  if (ord === 'series_marathon' && blk > 1) rules.marathon_count = blk;
  const kwEx = (document.getElementById('edKwExclude')?.value || '').trim();
  if (kwEx) rules.keyword_exclude = kwEx;
  const maxIt = parseInt(document.getElementById('edMaxItems')?.value || '0', 10);
  if (maxIt > 0) rules.max_items = maxIt;
  const minD = parseInt(document.getElementById('edMinDur')?.value || '0', 10);
  if (minD > 0) rules.min_duration = minD * 60;
  const maxD = parseInt(document.getElementById('edMaxDur')?.value || '0', 10);
  if (maxD > 0) rules.max_duration = maxD * 60;
  const yMin = parseInt(document.getElementById('edYearMin')?.value || '0', 10);
  if (yMin > 0) rules.year_min = yMin;
  const yMax = parseInt(document.getElementById('edYearMax')?.value || '0', 10);
  if (yMax > 0) rules.year_max = yMax;
  if (document.getElementById('edStrictAiredYear')?.checked) rules.strict_aired_year = true;
  const logoVal = (document.getElementById('edLogo')?.value || '').trim();
  if (logoVal) rules.logo_override = logoVal;
  const guideLbl = (document.getElementById('edGuideLabel')?.value || '').trim();
  if (guideLbl) rules.guide_label = guideLbl;
  const introMax = parseInt(document.getElementById('edSkipIntroMax')?.value || '0', 10);
  if (introMax > 0) rules.skip_intro_max = introMax;
  if (document.getElementById('edExcludeM3u')?.checked) rules.exclude_from_m3u = true;
  if (document.getElementById('edExcludeXmltv')?.checked) rules.exclude_from_xmltv = true;
  if (document.getElementById('edOnlyWatched')?.checked) rules.only_watched = true;
  const minRes = (document.getElementById('edMinRes')?.value || '').trim();
  if (minRes) rules.min_resolution = minRes;
  const maxRes = (document.getElementById('edMaxRes')?.value || '').trim();
  if (maxRes) rules.max_resolution = maxRes;
  const incSt = (document.getElementById('edIncStudios')?.value || '').split(',').map(s => s.trim()).filter(Boolean);
  if (incSt.length) rules.include_studios = incSt;
  const excSt = (document.getElementById('edExcStudios')?.value || '').split(',').map(s => s.trim()).filter(Boolean);
  if (excSt.length) rules.exclude_studios = excSt;
  const dp = (document.getElementById('edDaypart')?.value || '').trim();
  if (dp) rules.daypart = dp;
  const rMin = parseFloat(document.getElementById('edRatingMin')?.value || '0');
  if (rMin > 0) rules.rating_min = rMin;
  const incG = (document.getElementById('edIncGenres')?.value || '').split(',').map(s => s.trim()).filter(Boolean);
  if (incG.length) rules.include_genres = incG;
  const excG = (document.getElementById('edExcGenres')?.value || '').split(',').map(s => s.trim()).filter(Boolean);
  if (excG.length) rules.exclude_genres = excG;
  const pMode = (document.getElementById('edPathMode')?.value || '').trim();
  if (pMode) rules.path_mode = pMode;
  if (pMode === 'interleave' || pMode === 'balanced') {
    const pGrp = parseInt(document.getElementById('edPathInterleaveCount')?.value || '0', 10);
    if (pGrp > 0) rules.interleave_count = pGrp;
  }
  if (document.getElementById('edPathRepeat')?.checked) rules.path_repeat = true;
  const actH = (document.getElementById('edActiveHours')?.value || '').trim();
  if (actH) rules.active_hours = actH;
  const actD = (document.getElementById('edDaysOfWeek')?.value || '').trim();
  if (actD) rules.days_of_week = actD;
  if (!document.getElementById('edDedup')?.checked) rules.deduplicate = false;
  if (document.getElementById('edExclSpecials')?.checked) rules.include_specials = true;
  if (document.getElementById('edExcl3d')?.checked) rules.include_3d = true;
  if (document.getElementById('edExclStrm')?.checked) rules.include_strms = true;
  if (document.getElementById('edExclExtras')?.checked) rules.include_extras = true;
  if (document.getElementById('edNoOverlay')?.checked) rules.disable_overlay = true;
  if (document.getElementById('edNoBug')?.checked) rules.show_channel_bug = false;
  return {
    id: STATE.editingId || ('ptv_' + String(num).replace('.', '_')),
    number: num,
    name: document.getElementById('edName').value.trim() || ('Channel ' + num),
    source_type: document.getElementById('edType').value,
    source_paths: [...(STATE.edPaths || [])],
    groups: document.getElementById('edGroups').value.split(',').map(s => s.trim()).filter(Boolean),
    logo: document.getElementById('edLogo').value.trim(),
    filler_mode: document.getElementById('edFillers').value.trim(),
    enabled: document.getElementById('edEnabled').checked,
    catchup: document.getElementById('edCatchup').checked,
    radio: document.getElementById('edRadio').checked,
    favorite: document.getElementById('edFav').checked,
    rules
  };
}

function toggleMsMenu(menuId, ev) {
  if (ev) ev.stopPropagation();
  const target = document.getElementById(menuId);
  if (!target) return;
  const wasOpen = target.classList.contains('open');
  document.querySelectorAll('.ms-menu.open').forEach(m => m.classList.remove('open'));
  if (!wasOpen) target.classList.add('open');
}
const DEFAULT_GENRES_LIST = ['Action', 'Adventure', 'Animation', 'Comedy', 'Crime', 'Documentary', 'Drama', 'Family', 'Fantasy', 'Holiday', 'Horror', 'Music', 'Mystery', 'Romance', 'Sci-Fi', 'Thriller', 'Western'];
const MS_FIELDS = {
  inc:  { hidden: 'edIncStudios', menu: 'edIncStudiosMenu', lbl: 'edIncStudiosLbl', empty: 'Any', placeholder: 'Filter studios/networks...', noneMsg: 'No studios found in library', source: () => STATE.libStudios || [] },
  exc:  { hidden: 'edExcStudios', menu: 'edExcStudiosMenu', lbl: 'edExcStudiosLbl', empty: 'None', placeholder: 'Filter studios/networks...', noneMsg: 'No studios found in library', source: () => STATE.libStudios || [] },
  incG: { hidden: 'edIncGenres', menu: 'edIncGenresMenu', lbl: 'edIncGenresLbl', empty: 'Any', placeholder: 'Filter genres...', noneMsg: 'No genres found', source: () => (STATE.libGenres && STATE.libGenres.length) ? STATE.libGenres : DEFAULT_GENRES_LIST },
  excG: { hidden: 'edExcGenres', menu: 'edExcGenresMenu', lbl: 'edExcGenresLbl', empty: 'None', placeholder: 'Filter genres...', noneMsg: 'No genres found', source: () => (STATE.libGenres && STATE.libGenres.length) ? STATE.libGenres : DEFAULT_GENRES_LIST },
};
function onMsCheckChange(which) {
  const cfg = MS_FIELDS[which];
  if (!cfg) return;
  const vals = Array.from(document.querySelectorAll(`#${cfg.menu} input[type=checkbox]:checked`)).map(c => c.value);
  const hid = document.getElementById(cfg.hidden);
  const lbl = document.getElementById(cfg.lbl);
  if (hid) hid.value = vals.join(', ');
  if (lbl) lbl.textContent = vals.length === 0 ? cfg.empty : (vals.length <= 2 ? vals.join(', ') : `${vals.length} selected`);
}
function filterMsMenu(which, query) {
  const cfg = MS_FIELDS[which];
  if (!cfg) return;
  const q = (query || '').trim().toLowerCase();
  document.querySelectorAll(`#${cfg.menu} label.st-opt`).forEach(el => {
    el.style.display = (!q || (el.textContent || '').toLowerCase().includes(q)) ? 'flex' : 'none';
  });
}
function setMsFieldValue(which, rawOrArr) {
  const cfg = MS_FIELDS[which];
  if (!cfg) return;
  const menu = document.getElementById(cfg.menu);
  if (!menu) return;
  const selected = (Array.isArray(rawOrArr) ? rawOrArr : String(rawOrArr || '').split(','))
    .map(s => String(s || '').trim()).filter(Boolean);
  const wantedLow = new Set(selected.map(s => s.toLowerCase()));
  const seen = new Map();
  for (const s of cfg.source().concat(selected)) {
    const val = String(s || '').trim();
    if (val && !seen.has(val.toLowerCase())) seen.set(val.toLowerCase(), val);
  }
  const all = Array.from(seen.values()).sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' }));
  menu.innerHTML = '';
  if (!all.length) {
    const empty = document.createElement('span');
    empty.style.cssText = 'color:var(--muted);font-size:0.78rem;padding:2px 4px';
    empty.textContent = cfg.noneMsg;
    menu.appendChild(empty);
  } else {
    const srch = document.createElement('input');
    srch.type = 'text';
    srch.placeholder = cfg.placeholder;
    srch.style.cssText = 'font-size:0.78rem;padding:4px 7px;margin-bottom:4px';
    srch.oninput = () => filterMsMenu(which, srch.value);
    menu.appendChild(srch);
    for (const item of all) {
      const lbl = document.createElement('label');
      lbl.className = 'st-opt';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.value = item;
      cb.checked = wantedLow.has(item.toLowerCase());
      cb.onchange = () => { onMsCheckChange(which); scheduleRulePreview(); };
      lbl.appendChild(cb);
      lbl.appendChild(document.createTextNode(' ' + item));
      menu.appendChild(lbl);
    }
  }
  onMsCheckChange(which);
  menu.classList.remove('open');
}
function setStudiosValue(which, rawOrArr) { setMsFieldValue(which, rawOrArr); }
function toggleFillersMenu(ev) {
  toggleMsMenu('edFillersMenu', ev);
}
function onFillerCheckChange() {
  const vals = Array.from(document.querySelectorAll('#edFillersMenu input[type=checkbox]:checked')).map(c => c.value);
  document.getElementById('edFillers').value = vals.join(',');
  document.getElementById('edFillersLbl').textContent = vals.length ? vals.join(', ') : 'Global Default';
}
function setFillersValue(csv) {
  const wanted = new Set(String(csv || '').split(',').map(s => s.trim().toLowerCase()).filter(Boolean));
  document.querySelectorAll('#edFillersMenu input[type=checkbox]').forEach(c => { c.checked = wanted.has(c.value); });
  onFillerCheckChange();
  document.getElementById('edFillersMenu')?.classList.remove('open');
}
document.addEventListener('click', () => {
  document.querySelectorAll('.ms-menu.open').forEach(m => m.classList.remove('open'));
});

async function previewEditor(page = 0) {
  STATE.previewPage = Math.max(0, Number(page) || 0);
  const p = collectEditorPayload();
  if (!p) return;
  p.page = STATE.previewPage;
  const box = document.getElementById('previewBox');
  box.style.display = 'block';
  box.innerHTML = '<span style="color:var(--muted)">Testing lineup...</span>';
  const res = await withBusy('PREVIEWING LINEUP...', () =>
    fetch(apiUrl('/api/preview'), { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(p) }).then(r => r.json())
  );
  renderPreviewBox(res);
}

async function saveEditor() {
  const p = collectEditorPayload();
  if (!p) return;
  if (p.source_paths && p.source_paths.length) {
    try {
      const chk = await fetch(apiUrl('/api/check-source'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paths: p.source_paths, source_type: p.source_type })
      }).then(r => r.json());
      if (chk && chk.reachable === false) {
        const warnEl = document.getElementById('edSourceWarn');
        if (warnEl) {
          warnEl.textContent = 'Warning: No reachable media was found in the selected path(s). This channel will not appear in the EPG unless media is added or you choose another path.';
          warnEl.style.display = 'block';
        }
        if (!confirm('No reachable media was found in the selected path(s). Results will not show in the EPG. Save anyway?')) {
          return;
        }
      }
    } catch (e) {}
  }
  await withBusy('SAVING CHANNEL...', async () => {
    await fetch(apiUrl('/api/channels'), { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(p) });
    clearChannelDraft(STATE.editingId || 'new');
    closeEditor();
    renderDraftRestoreBanner();
    await loadAll();
  }, 0);
}

async function delCh(id) {
  if (!confirm('Delete channel ' + id + '?')) return;
  await withBusy('DELETING CHANNEL...', async () => {
    await fetch(apiUrl('/api/channels/' + encodeURIComponent(id)), { method:'DELETE' });
    await loadAll();
  }, 0);
}

async function clearAllChannels() {
  const cnt = (STATE.channels || []).length;
  if (!cnt) { toast('No channels to delete.', 'info'); return; }
  if (!confirm('Delete ALL ' + cnt + ' channels on ' + (STATE.activePeerName || 'this box') + ' so you can start clean?')) return;
  await withBusy('DELETING ALL CHANNELS...', async () => {
    const res = await fetch(apiUrl('/api/channels'), { method: 'DELETE' }).then(r => r.json()).catch(() => ({}));
    toast('Deleted ' + (res.removed ?? cnt) + ' channels — starting clean.', 'ok');
    await loadAll();
  }, 0);
}

let AI_DRAFT_CHANNEL = null;
let _MATCH_ABORT_CTRL = null;

function cancelActiveMatch() {
  if (_MATCH_ABORT_CTRL) {
    try { _MATCH_ABORT_CTRL.abort(); } catch (e) {}
    _MATCH_ABORT_CTRL = null;
  }
}

function _resetAiBuilderSection() {
  cancelActiveMatch();
  AI_DRAFT_CHANNEL = null;
  STATE.aiPackChannels = [];
  ['aiPromptInput'].forEach(id => { const el = document.getElementById(id); if (el) el.value = ''; });
  ['aiPackBox', 'aiReviewBox', 'aiPreviewBox', 'aiBuildMsg', 'aiBtnPreview'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.style.display = 'none';
  });
  updateUnifiedMakeChannelBtn();
}

function createAiChannel() {
  openSmartPicks(true);
}

function closeAiBuilder() {
  document.getElementById('smartPicksModal')?.classList.remove('open');
}

function showAiMsg(txt, isErr = false, pending = false) {
  const el = document.getElementById('aiBuildMsg');
  el.textContent = pending ? String(txt || '').replace(/[.]+$/, '') : txt;
  el.classList.toggle('busy-dots', !!pending && !isErr);
  el.style.display = 'block';
  el.style.background = isErr ? 'rgba(231,76,60,0.22)' : 'rgba(39,174,96,0.22)';
  el.style.borderColor = isErr ? 'var(--red)' : 'var(--green)';
  el.style.color = isErr ? '#ffcfcb' : '#d4f7e0';
}

async function runAiChannelSearch() {
  const promptTxt = (document.getElementById('aiPromptInput').value || '').trim();
  if (!promptTxt) { showAiMsg('Enter a channel description first.', true); return; }
  showAiMsg('Generating channel blueprint', false, true);
  document.getElementById('aiPreviewBox').style.display = 'none';
  const res = await withBusy('GENERATING AI CHANNEL', () => fetch(apiUrl('/api/ai/channel'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ prompt: promptTxt, preview_only: true })
  }).then(r => r.json()));
  if (!res.ok || !res.channel) {
    showAiMsg(res.error || 'AI channel generation failed.', true);
    return;
  }
  AI_DRAFT_CHANNEL = res.channel;
  AI_DRAFT_CHANNEL._usedLocalFallback = Boolean(res.used_local_fallback);
  if (res.used_local_fallback) {
    showAiMsg('OpenRouter AI is disabled or has no API key — built locally from your Kodi library (no API key needed).', false);
    showToast('AI disabled/no key — built channel locally.', 'info');
  } else {
    document.getElementById('aiBuildMsg').style.display = 'none';
  }
  document.getElementById('aiRevName').value = AI_DRAFT_CHANNEL.name || '';
  document.getElementById('aiRevNum').value = AI_DRAFT_CHANNEL.number || 1;
  document.getElementById('aiRevGroups').value = (AI_DRAFT_CHANNEL.groups || []).join(', ');
  document.getElementById('aiRevSrcType').value = AI_DRAFT_CHANNEL.source_type || '';
  document.getElementById('aiRevPaths').textContent = (AI_DRAFT_CHANNEL.source_paths || []).join(' | ') || '(none)';
  const rTxt = Object.entries(AI_DRAFT_CHANNEL.rules || {}).map(([k, v]) => `${k}=${v}`).join(', ') || 'default';
  document.getElementById('aiRevRules').textContent = rTxt;
  document.getElementById('aiReviewBox').style.display = 'block';
  document.getElementById('aiBtnPreview').style.display = 'inline-block';
  STATE.aiPackChannels = [];
  const pBox = document.getElementById('aiPackBox');
  if (pBox) pBox.style.display = 'none';
  const itemCnt = ((AI_DRAFT_CHANNEL.rules || {}).ai_items || []).length;
  const pvBox = document.getElementById('aiPreviewBox');
  if (pvBox) {
    pvBox.style.display = 'block';
    pvBox.innerHTML =
      `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">` +
      `<span><b>Channel blueprint ready</b>${itemCnt ? ` (${itemCnt} entries)` : ''}. Add now to match in background, or wait for a full Kodi library match:</span>` +
      `<span style="display:flex;gap:6px"><button type="button" class="sec" onclick="previewAiBuild()">Wait for Full Match</button><button type="button" class="blue" onclick="approveAiChannel(true)">Add Now (Background Match)</button></span></div>`;
  }
  updateUnifiedMakeChannelBtn();
}

function _collectAiDraft() {
  if (!AI_DRAFT_CHANNEL) return null;
  return {
    ...AI_DRAFT_CHANNEL,
    name: document.getElementById('aiRevName').value.trim() || AI_DRAFT_CHANNEL.name,
    number: parseFloat(document.getElementById('aiRevNum').value) || AI_DRAFT_CHANNEL.number,
    groups: document.getElementById('aiRevGroups').value.split(',').map(s => s.trim()).filter(Boolean),
  };
}

async function previewAiBuild() {
  const draft = _collectAiDraft();
  if (!draft) return false;
  cancelActiveMatch();
  const ctrl = new AbortController();
  _MATCH_ABORT_CTRL = ctrl;
  const box = document.getElementById('aiPreviewBox');
  box.style.display = 'block';
  box.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px"><span><span class="spin" style="display:inline-block;width:13px;height:13px;border:2px solid rgba(93,173,226,0.3);border-top-color:var(--accent);border-radius:50%;animation:spin .8s linear infinite;vertical-align:middle;margin-right:6px"></span>Matching against your full Kodi library...</span><span style="display:flex;gap:6px"><button type="button" class="sec" onclick="cancelActiveMatch()">Cancel</button><button type="button" class="blue" onclick="cancelActiveMatch();approveAiChannel(true)">Add Now (Background)</button></span></div>`;
  let res;
  try {
    res = await fetch(apiUrl('/api/preview'), {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(draft), signal: ctrl.signal
    }).then(r => r.json());
  } catch (e) {
    if (e && e.name === 'AbortError') {
      box.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px"><span style="color:var(--muted)">Match canceled. You can still add the channel now and match in background.</span><button type="button" class="blue" onclick="approveAiChannel(true)">Add Now (Background Match)</button></div>`;
      return false;
    }
    throw e;
  } finally {
    if (_MATCH_ABORT_CTRL === ctrl) _MATCH_ABORT_CTRL = null;
  }
  const items = res.items || [];
  const missing = res.missing || [];
  const missHtml = missing.length
    ? `<div style="margin-top:8px;padding-top:6px;border-top:1px dashed rgba(255,255,255,0.12);color:var(--muted);opacity:0.75;font-size:0.78rem">Missing (auto-added when scanned into Kodi): ${missing.join(' | ')}</div>`
    : '';
  const summary = `<b>Matched ${res.count || 0}</b> of ${res.raw_count || 0} sampled · ~${res.total_duration_min || 0}m total (~${res.avg_duration_min || 0}m avg)`;
  if (!items.length) {
    box.innerHTML = `<div style="color:#ff9f96">${summary}<br><small>No items matched — try another description or inspect paths.</small></div>${missHtml}`;
    showAiMsg(missing.length ? 'No local matches yet, but missing list items will auto-populate when added to Kodi.' : 'This generated channel yields no reachable media and cannot be approved/added. Try another description.', !missing.length);
    return missing.length > 0;
  }
  const rows = items.map((it, idx) => {
    const metaBits = [it.duration_min ? `${it.duration_min}m` : '', it.mpaa || '', it.genre || ''].filter(Boolean).join(' · ');
    const se = it.se ? ` <span class="badge">${it.se}</span>` : '';
    return `<div style="display:flex;justify-content:space-between;gap:8px;padding:3px 0;border-bottom:1px solid rgba(255,255,255,0.08)"><div><b style="color:var(--accent)">${idx + 1}.</b> ${it.title}${se}</div><div style="color:var(--muted);font-size:0.76rem;white-space:nowrap">${metaBits}</div></div>`;
  }).join('');
  box.innerHTML = `<div style="margin-bottom:6px">${summary}</div>${rows}${missHtml}`;
  if (!AI_DRAFT_CHANNEL || !AI_DRAFT_CHANNEL._usedLocalFallback) {
    document.getElementById('aiBuildMsg').style.display = 'none';
  }
  return true;
}

async function approveAiChannel(blind = true) {
  const draft = _collectAiDraft();
  if (!draft) return;
  cancelActiveMatch();
  const btn = document.getElementById('btnUnifiedMakeChannel');
  await withBtnBusy(btn, 'Adding', async () => {
    if (!blind) {
      const ok = await previewAiBuild();
      if (!ok) return;
    }
    await fetch(apiUrl('/api/channels'), {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(Object.assign({}, draft, { background_match: !!blind }))
    });
    closeAiBuilder();
    showToast(`Added "${draft.name}" — matching & building guide in background.`, 'ai');
    await loadAll();
  }, { escalateLabel: 'ADDING CHANNEL', fallbackText: '+ Make Channel' });
}

STATE.smartPickTab = 'ai';
function switchSmartPickTab(tab, btn) {
  STATE.smartPickTab = tab || 'ai';
  document.querySelectorAll('#spTabs .inst-tab').forEach(b => b.classList.toggle('active', b.dataset.sp === STATE.smartPickTab));
  document.querySelectorAll('#smartPicksModal .sp-pane').forEach(p => { p.style.display = (p.id === 'sp-pane-' + STATE.smartPickTab) ? 'block' : 'none'; });
  updateUnifiedMakeChannelBtn();
}
function updateUnifiedMakeChannelBtn() {
  const btn = document.getElementById('btnUnifiedMakeChannel');
  if (!btn) return;
  const tab = STATE.smartPickTab || 'ai';
  if (tab === 'ai' && (STATE.aiPackChannels || []).length) {
    btn.textContent = `Add All ${STATE.aiPackChannels.length} Channels`;
  } else {
    btn.textContent = '+ Make Channel';
  }
}
async function makeChannelFromSmartPicker() {
  const tab = STATE.smartPickTab || 'ai';
  if (tab === 'ai') {
    if ((STATE.aiPackChannels || []).length) {
      await saveAiPack();
    } else if (AI_DRAFT_CHANNEL) {
      await approveAiChannel();
    } else {
      await runAiChannelSearch();
    }
  } else if (tab === 'library') {
    await createChannelFromSmartPicks();
  } else {
    await createTraktChannel();
  }
}
async function refreshAiKeyStatus() {
  const badge = document.getElementById('aiKeyBadge');
  const btn = document.getElementById('aiKeyCfgBtn');
  if (!badge && !btn) return;
  try {
    const res = await fetch(apiUrl('/api/settings')).then(r => r.json());
    const vals = res.settings || {};
    const hasKey = !!vals.Open_Router_APIKEY_set;
    const enabled = !!vals.Allow_Artificial_Intelligence;
    if (badge) {
      badge.style.display = 'inline-block';
      badge.textContent = (hasKey && enabled) ? '✓ OpenRouter AI Ready' : (hasKey ? 'AI Disabled' : 'No AI Key (Local Mode)');
      badge.style.color = (hasKey && enabled) ? 'var(--green)' : '#f8c471';
      badge.style.borderColor = (hasKey && enabled) ? 'var(--green)' : '#f39c12';
    }
    if (btn) {
      btn.textContent = hasKey ? 'AI Settings' : 'Set AI Key';
      btn.className = hasKey ? 'sec' : 'blue';
    }
  } catch (e) {}
}
function openSmartPicks(focusAi = false) {
  _resetAiBuilderSection();
  switchSmartPickTab(focusAi ? 'ai' : (STATE.smartPickTab || 'ai'));
  document.getElementById('smartPicksModal').classList.add('open');
  refreshAiKeyStatus();
  loadMyTraktLists(true);
  if (focusAi) setTimeout(() => document.getElementById('aiPromptInput')?.focus(), 50);
}

async function runSmartPicks(limit = 25) {
  const q = document.getElementById('spPrompt').value.trim() || 'good movies for Friday night';
  const box = document.getElementById('spResults');
  box.style.display = 'block';
  box.innerHTML = '<span style="color:var(--muted)">Searching your Kodi library...</span>';
  const res = await fetch(apiUrl('/api/recommend'), {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ prompt: q, limit })
  }).then(r => r.json());
  STATE.lastSmartSpec = res.suggested_channel || null;
  const picks = res.picks || [];
  STATE.lastSmartPicks = picks;
  STATE.lastSmartTotal = Number(res.total_matched || picks.length);
  if (!picks.length) { box.textContent = 'No matching library items found.'; return; }
  const fmtDur = m => m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m}m`;
  const r = (STATE.lastSmartSpec && STATE.lastSmartSpec.rules) || {};
  const ruleBits = [];
  if (r.include_genres && r.include_genres.length) ruleBits.push(`Genres: ${r.include_genres.join(', ')}`);
  if (r.exclude_genres && r.exclude_genres.length) ruleBits.push(`Exclude: ${r.exclude_genres.join(', ')}`);
  if (r.year_min || r.year_max) ruleBits.push(`Years: ${r.year_min || '*'}-${r.year_max || '*'}`);
  if (r.rating_min) ruleBits.push(`Rating ≥ ${r.rating_min}`);
  if (r.min_resolution) ruleBits.push(`Min Res: ${r.min_resolution.toUpperCase()}`);
  if (r.order) ruleBits.push(`Order: ${r.order}`);
  const ruleBar = `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;padding-bottom:6px;border-bottom:1px solid rgba(255,255,255,0.12)"><span style="font-size:0.75rem;color:var(--accent)"><b>Guidelines:</b> ${escHtml(ruleBits.join(' · ') || 'Default')}</span><button type="button" class="sec" style="padding:2px 8px;font-size:0.74rem" onclick="editSmartPicksRules()" title="Open these parsed rules in the Channel Editor before saving">Edit Rules</button></div>`;
  const moreBtn = STATE.lastSmartTotal > picks.length && limit < 100
    ? `<button type="button" class="sec" style="padding:2px 7px;font-size:0.74rem" onclick="runSmartPicks(${Math.min(100, limit + 25)})">Show More (${STATE.lastSmartTotal} total)</button>`
    : '';
  const hdr = `${ruleBar}<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;padding-bottom:4px;border-bottom:1px solid rgba(255,255,255,0.12)"><span id="spPickSummary" style="color:var(--muted)"></span><span style="display:flex;gap:6px">${moreBtn}<button type="button" class="sec" style="padding:2px 7px;font-size:0.74rem" onclick="toggleAllSmartPicks(true)">All</button><button type="button" class="sec" style="padding:2px 7px;font-size:0.74rem" onclick="toggleAllSmartPicks(false)">None</button></span></div>`;
  box.innerHTML = hdr + picks.map((p, i) => {
    const ep = p.episodes ? `${p.episodes} eps · ` : '';
    const dur = p.duration_min ? `${p.type === 'show' ? '~' : ''}${fmtDur(p.duration_min)}` : 'n/a';
    return `<label style="display:flex;align-items:flex-start;gap:7px;padding:3px 0;cursor:pointer;margin:0"><input type="checkbox" class="sp-pick-chk" data-idx="${i}" checked onchange="updateSmartPicksSummary()" style="width:auto;margin-top:3px;flex:0 0 auto" /><span><b>${i+1}. ${escHtml(p.title)}</b> (${p.year || '-'}) · ★${p.rating || 0} · ${ep}${dur} · <span style="color:var(--muted)">${escHtml((p.genres||[]).join(', '))} ${p.imdb ? '['+escHtml(p.imdb)+']' : ''}</span></span></label>`;
  }).join('');
  updateSmartPicksSummary();
}
function editSmartPicksRules() {
  if (!STATE.lastSmartSpec) return;
  const spec = Object.assign({}, STATE.lastSmartSpec, { id: '', number: nextAvailableChannelNumber(), enabled: true });
  document.getElementById('smartPicksModal')?.classList.remove('open');
  openEditor(spec);
}

function toggleAllSmartPicks(checked) {
  document.querySelectorAll('#spResults .sp-pick-chk').forEach(c => { c.checked = !!checked; });
  updateSmartPicksSummary();
}

function updateSmartPicksSummary() {
  const el = document.getElementById('spPickSummary');
  const picks = STATE.lastSmartPicks || [];
  if (!el) return;
  const fmtDur = m => m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m}m`;
  let cnt = 0, totalMin = 0;
  document.querySelectorAll('#spResults .sp-pick-chk:checked').forEach(c => {
    const p = picks[Number(c.dataset.idx)];
    if (!p) return;
    cnt += 1;
    totalMin += Number(p.duration_min || 0);
  });
  const totMatched = Math.max(picks.length, Number(STATE.lastSmartTotal || 0));
  el.innerHTML = `<b>${cnt}</b> of ${picks.length} shown (${totMatched} total matches)${totalMin > 0 ? ` · Total: <b>${fmtDur(totalMin)}</b>` : ''}` +
    (cnt === picks.length ? ' <span style="color:var(--green)">(Dynamic: auto-fills with all matching &amp; new library items)</span>' : ' <span style="color:var(--muted)">(Hand-picked subset)</span>');
}

async function createChannelFromSmartPicks() {
  const q = document.getElementById('spPrompt').value.trim() || 'Friday Night Picks';
  const picks = STATE.lastSmartPicks || [];
  const chks = Array.from(document.querySelectorAll('#spResults .sp-pick-chk'));
  let selected_items = null;
  if (picks.length && chks.length) {
    const checked = chks.filter(c => c.checked);
    if (!checked.length) {
      showToast('Select at least one pick first.', 'error');
      return;
    }
    // Only pin static items when the user manually unchecked some picks; when all are checked,
    // use dynamic rules/paths so the channel self-fills with all matching & newly scanned media.
    if (checked.length < chks.length) {
      selected_items = checked.map(c => {
        const p = picks[Number(c.dataset.idx)];
        if (!p) return null;
        const ids = {};
        if (p.imdb) ids.imdb = p.imdb;
        if (p.tmdb) ids.tmdb = p.tmdb;
        return { title: p.title, year: p.year || 0, type: p.type || 'movie', ids };
      }).filter(Boolean);
    }
  }
  const body = { prompt: q, local_only: true };
  if (selected_items) body.selected_items = selected_items;
  const btn = document.getElementById('btnUnifiedMakeChannel');
  let res;
  await withBtnBusy(btn, 'Creating', async () => {
    res = await fetch(apiUrl('/api/ai/channel'), {
      method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body)
    }).then(r => r.json());
  }, { escalateLabel: 'CREATING CHANNEL', fallbackText: '+ Make Channel' });
  if (res.ok) {
    document.getElementById('smartPicksModal').classList.remove('open');
    STATE.highlightChannelId = (res.channel && res.channel.id) || '';
    switchTab('channels');
    showToast(`Created channel: ${res.channel.number}. ${res.channel.name}`, 'ai');
    await loadAll();
  } else {
    showToast(res.error || 'Could not create channel from picks.', 'error');
  }
}

function goToAiSetting(inputId) {
  document.getElementById('smartPicksModal')?.classList.remove('open');
  switchTab('settings');
  switchSettingsSub('ai');
  if (inputId === 'set_Open_Router_APIKEY') {
    const chk = document.getElementById('set_Allow_Artificial_Intelligence');
    if (chk && !chk.checked) {
      chk.checked = true;
      toggleOpenRouterField();
    }
  }
  const inp = document.getElementById(inputId);
  if (inp) {
    const det = inp.closest('details');
    if (det) det.open = true;
    setTimeout(() => { inp.scrollIntoView({ behavior: 'smooth', block: 'center' }); inp.focus(); }, 60);
  }
}
function goToMdblistKeySetting() { goToAiSetting('set_MDBList_APIKEY'); }
function goToAiKeySetting() { goToAiSetting('set_Open_Router_APIKEY'); }

let _TRAKT_POLL_TIMER = null;
async function openTraktAuthModal() {
  try {
    const res = await fetch(apiUrl('/api/settings')).then(r => r.json());
    const vals = res.settings || {};
    document.getElementById('traktModalCid').value = vals.Trakt_Client_ID || '';
    document.getElementById('traktModalUser').value = vals.Trakt_Username || '';
    const secEl = document.getElementById('traktModalSecret');
    if (secEl) {
      secEl.value = '';
      secEl.placeholder = vals.Trakt_Client_Secret_set ? '•••••••• (Saved)' : 'Optional Client Secret';
    }
  } catch (e) {}
  document.getElementById('traktDeviceCodeBox').style.display = 'none';
  document.getElementById('traktAuthModal').classList.add('open');
  startTraktDeviceFlow();
}

function closeTraktAuthModal() {
  if (_TRAKT_POLL_TIMER) { clearInterval(_TRAKT_POLL_TIMER); _TRAKT_POLL_TIMER = null; }
  document.getElementById('traktAuthModal').classList.remove('open');
}

function refreshTraktQr(overrideUrl) {
  const targetUrl = overrideUrl || 'https://trakt.tv/activate';
  document.getElementById('traktAuthLink').href = targetUrl;
  document.getElementById('traktAuthLink').textContent = 'Open Authorize Page →';
  document.getElementById('traktQrImg').src = '/api/qr?url=' + encodeURIComponent(targetUrl);
}

async function startTraktDeviceFlow() {
  const cid = (document.getElementById('traktModalCid')?.value || '').trim();
  const csec = (document.getElementById('traktModalSecret')?.value || '').trim();
  const codeBox = document.getElementById('traktDeviceCodeBox');
  if (cid || csec) {
    const patch = {};
    if (cid) patch.Trakt_Client_ID = cid;
    if (csec) patch.Trakt_Client_Secret = csec;
    await fetch(apiUrl('/api/settings'), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch)
    });
  }
  codeBox.style.display = 'block';
  codeBox.textContent = '...';
  document.getElementById('traktDeviceStatus').textContent = 'Generating Trakt device code...';
  refreshTraktQr('https://trakt.tv/activate');

  const res = await fetch('/api/trakt/device/start', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ client_id: cid, client_secret: csec })
  }).then(r => r.json());
  if (!res.ok || !res.user_code) {
    codeBox.style.display = 'none';
    document.getElementById('traktDeviceStatus').textContent = res.error || 'Could not start Trakt device auth.';
    return;
  }
  const verifyUrl = res.verification_url || 'https://trakt.tv/activate';
  const qrUrl = res.qr_url || (verifyUrl.replace(/[/]+$/, '') + '/' + res.user_code);
  codeBox.textContent = res.user_code;
  refreshTraktQr(qrUrl);
  document.getElementById('traktDevicePrompt').innerHTML = 'Scan the QR code or click <b>Open Authorize Page &rarr;</b> to approve on Trakt (code pre-filled):';
  document.getElementById('traktDeviceStatus').textContent = `Waiting for authorization of code ${res.user_code}...`;

  if (_TRAKT_POLL_TIMER) clearInterval(_TRAKT_POLL_TIMER);
  const devCode = res.device_code;
  const pollMs = Math.max(3, res.interval || 5) * 1000;
  _TRAKT_POLL_TIMER = setInterval(async () => {
    const pr = await fetch('/api/trakt/device/poll', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ device_code: devCode, client_id: cid, client_secret: csec })
    }).then(r => r.json()).catch(() => ({ status: 'error' }));
    if (pr.ok && pr.status === 'authorized') {
      clearInterval(_TRAKT_POLL_TIMER);
      _TRAKT_POLL_TIMER = null;
      if (pr.username) {
        document.getElementById('traktModalUser').value = pr.username;
        const setUsr = document.getElementById('set_Trakt_Username');
        if (setUsr) setUsr.value = pr.username;
      }
      document.getElementById('traktDeviceStatus').textContent = `Authorized! Connected as @${pr.username || 'trakt_user'}.`;
      updateTraktLinkedUI(true);
      showToast(`Trakt device authorized${pr.username ? ' as @' + pr.username : ''}!`, 'success');
      if (document.getElementById('smartPicksModal')?.classList.contains('open')) loadMyTraktLists(true);
    } else if (pr.status === 'expired' || pr.status === 'error') {
      clearInterval(_TRAKT_POLL_TIMER);
      _TRAKT_POLL_TIMER = null;
      document.getElementById('traktDeviceStatus').textContent = pr.error || 'Device code expired — click New Code to retry.';
    }
  }, pollMs);
}

async function saveTraktAuthModal() {
  const cid = (document.getElementById('traktModalCid')?.value || '').trim();
  const csec = (document.getElementById('traktModalSecret')?.value || '').trim();
  const usr = (document.getElementById('traktModalUser')?.value || '').trim();
  const payload = { Trakt_Client_ID: cid, Trakt_Username: usr };
  if (csec) payload.Trakt_Client_Secret = csec;
  const res = await fetch(apiUrl('/api/settings'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  }).then(r => r.json());
  if (res && res.ok) {
    const setCid = document.getElementById('set_Trakt_Client_ID');
    const setUsr = document.getElementById('set_Trakt_Username');
    if (setCid) setCid.value = cid;
    if (setUsr) setUsr.value = usr;
    closeTraktAuthModal();
    showToast('Trakt settings saved!', 'success');
    if (document.getElementById('smartPicksModal')?.classList.contains('open')) loadMyTraktLists(true);
  } else {
    showToast('Failed to save Trakt settings.', 'error');
  }
}

async function loadMyLists(silent = false) {
  const box = document.getElementById('traktSearchLists');
  if (!box) return;
  try {
    const res = await fetch('/api/lists/user').then(r => r.json());
    if (!res.ok) {
      if (!silent) {
        box.style.display = 'flex';
        box.innerHTML = `<span style="color:#ff9f96;font-size:0.8rem">${escHtml(res.error || 'Set Trakt Client ID or MDBList API Key in Settings first.')}</span>`;
      }
      return;
    }
    const lists = res.lists || [];
    if (!lists.length) {
      if (!silent) {
        box.style.display = 'flex';
        box.innerHTML = '<span style="color:var(--muted);font-size:0.8rem">No user lists found across Trakt or MDBList.</span>';
      }
      return;
    }
    box.style.display = 'flex';
    box.innerHTML = '';
    for (const lst of lists) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lib-item';
      const srcTag = (lst.source === 'mdblist') ? '[MDBList]' : '[Trakt]';
      btn.textContent = `${srcTag} ${lst.name}` + (lst.item_count ? ` (${lst.item_count})` : '');
      btn.onclick = () => {
        document.getElementById('traktUrl').value = lst.path;
        previewTraktList(lst.path, lst.name);
      };
      box.appendChild(btn);
    }
  } catch (e) {}
}

async function loadMyTraktLists(silent = false) { return loadMyLists(silent); }

async function searchTraktLists(overrideQuery) {
  const q = (overrideQuery !== undefined) ? overrideQuery : (document.getElementById('traktSearchInput')?.value || '').trim();
  const box = document.getElementById('traktSearchLists');
  if (!box) return;
  box.style.display = 'flex';
  box.innerHTML = '<span style="color:var(--muted);font-size:0.8rem">Searching Trakt &amp; MDBList lists...</span>';
  const res = await withBusy('SEARCHING LISTS...', () =>
    fetch(apiUrl('/api/trakt/search?q=' + encodeURIComponent(q))).then(r => r.json())
  );
  if (!res.ok) {
    box.innerHTML = `<span style="color:#ff9f96;font-size:0.8rem">${escHtml(res.error || 'List search failed.')}</span>`;
    return;
  }
  const lists = res.lists || [];
  if (!lists.length) {
    box.innerHTML = '<span style="color:var(--muted);font-size:0.8rem">No matching Trakt or MDBList lists found.</span>';
    return;
  }
  box.innerHTML = '';
  for (const lst of lists) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'lib-item';
    const srcTag = (lst.source === 'mdblist') ? '[MDBList]' : '[Trakt]';
    btn.textContent = `${srcTag} ${lst.name} (@${lst.user} · ${lst.item_count || 0})`;
    btn.onclick = () => {
      document.getElementById('traktUrl').value = lst.path;
      previewTraktList(lst.path, lst.name);
    };
    box.appendChild(btn);
  }
}

async function previewPresetLists(kind, label) {
  const box = document.getElementById('traktResults');
  const listsBox = document.getElementById('traktSearchLists');
  box.style.display = 'block';
  setInlineBusy(box, `Fetching ${label} across Trakt & MDBList & matching library`);
  const res = await withBusy('SEARCHING LISTS', () => fetch('/api/lists/preset?kind=' + encodeURIComponent(kind)).then(r => r.json()));
  clearInlineBusy(box);
  if (!res.ok) { box.textContent = res.error || 'Preset lookup failed.'; return; }
  const firstPath = res.path || ('trakt://' + kind);
  STATE.lastTrakt = { path: firstPath, name: label, matched: res.matched || 0 };
  document.getElementById('traktUrl').value = firstPath;
  const srcs = (res.sources || []).join(' + ') || 'Trakt';
  const missHtml = (res.missing && res.missing.length) ? `<br><span style="color:var(--muted);opacity:0.72">Missing (auto-added when scanned into Kodi): ${res.missing.join(' | ')}</span>` : '';
  box.innerHTML = `<b>Matched ${res.matched || 0} of ${res.total || 0} items (${srcs}) in your Kodi library</b><br>` + ((res.sample || []).join(' | ') || 'No local matches found.') + missHtml;
  if (listsBox && (res.lists || []).length) {
    listsBox.style.display = 'flex';
    listsBox.innerHTML = '';
    for (const lst of res.lists) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lib-item';
      const srcTag = (lst.source === 'mdblist') ? '[MDBList]' : '[Trakt]';
      btn.textContent = `${srcTag} ${lst.name}` + (lst.item_count ? ` (${lst.item_count})` : '');
      btn.onclick = () => { document.getElementById('traktUrl').value = lst.path; previewTraktList(lst.path, lst.name); };
      listsBox.appendChild(btn);
    }
  }
}

async function previewTraktList(path, name) {
  if (!path) return;
  cancelActiveMatch();
  const ctrl = new AbortController();
  _MATCH_ABORT_CTRL = ctrl;
  STATE.lastTrakt = { path, name: name || path.split('/').pop(), matched: 0 };
  const box = document.getElementById('traktResults');
  box.style.display = 'block';
  const isMdb = String(path).toLowerCase().includes('mdblist');
  box.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px"><span><span class="spin" style="display:inline-block;width:13px;height:13px;border:2px solid rgba(93,173,226,0.3);border-top-color:var(--accent);border-radius:50%;animation:spin .8s linear infinite;vertical-align:middle;margin-right:6px"></span>Fetching ${isMdb ? 'MDBList' : 'Trakt'} list &amp; matching IMDb/TMDB/TVDB IDs...</span><button type="button" class="sec" onclick="cancelActiveMatch()">Cancel</button></div>`;
  let res;
  try {
    res = await fetch(apiUrl('/api/trakt/preview'), {
      method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ path }), signal: ctrl.signal
    }).then(r => r.json());
  } catch (e) {
    if (e && e.name === 'AbortError') {
      box.innerHTML = '<span style="color:var(--muted)">Match canceled. Click <b>+ Make Channel</b> below to add this list now and match in background.</span>';
      return;
    }
    throw e;
  } finally {
    if (_MATCH_ABORT_CTRL === ctrl) _MATCH_ABORT_CTRL = null;
  }
  if (res.error) { box.textContent = res.error; return; }
  STATE.lastTrakt.matched = res.matched || 0;
  STATE.lastTrakt.groups = (res.detected_groups && res.detected_groups.length) ? res.detected_groups : [String(path).includes('show') ? 'TV Shows' : 'Movies'];
  const srcLabel = res.source === 'mdblist' ? 'MDBList' : 'Trakt';
  const missHtml = (res.missing && res.missing.length) ? `<br><span style="color:var(--muted);opacity:0.72">Missing (auto-added when scanned into Kodi): ${res.missing.join(' | ')}</span>` : '';
  box.innerHTML = `<b>Matched ${res.matched || 0} of ${res.total || 0} ${srcLabel} items in your Kodi library</b><br>` + ((res.sample || []).join(' | ') || 'No local matches found.') + missHtml;
}

async function createTraktChannel() {
  cancelActiveMatch();
  const rawUrl = (document.getElementById('traktUrl')?.value || '').trim();
  const t = (STATE.lastTrakt && STATE.lastTrakt.path) ? STATE.lastTrakt : (rawUrl ? { path: rawUrl, name: rawUrl.split('/').pop(), matched: 0 } : null);
  if (!t || !t.path) { showToast('Pick or paste a Trakt/MDBList URL first.', 'warn'); return; }
  const nextNum = nextAvailableChannelNumber();
  const newId = 'trakt_' + nextNum + '_' + (Date.now() % 10000);
  const btn = document.getElementById('btnUnifiedMakeChannel');
  await withBtnBusy(btn, 'Creating', async () => {
    const res = await fetch(apiUrl('/api/channels'), {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({
        id: newId,
        number: nextNum,
        name: t.name || 'List Channel',
        source_type: 'trakt',
        source_paths: [t.path],
        groups: (t.groups && t.groups.length) ? t.groups : [t.path.includes('show') ? 'TV Shows' : 'Movies'],
        rules: { order: 'default' },
        materialize_m3u: true,
        background_match: !t.matched
      })
    }).then(r => r.json());
    if (!res || res.ok === false) {
      showToast((res && res.error) || 'Failed to create channel.', 'error');
      return;
    }
    document.getElementById('smartPicksModal').classList.remove('open');
    STATE.highlightChannelId = res.id || newId;
    switchTab('channels');
    showToast(`Created channel: ${nextNum}. ${t.name || 'List Channel'}${!t.matched ? ' (matching in background)' : ''}`, 'success');
    await loadAll();
  }, { escalateLabel: 'CREATING CHANNEL', fallbackText: '+ Make Channel' });
}

async function cleanStartReset() {
  if (!confirm('Clean Start: Wipe ALL channels, schedules, DVR recordings, timers, cached logos, and PVR guide data?')) return;
  await withBusy('RESETTING...', async () => {
    await fetch(apiUrl('/api/reset'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    showToast('Clean Start complete — channels & PVR reset.', 'success');
    await loadAll();
  }, 0);
}

async function loadGuide() {
  const data = await fetch(apiUrl('/api/guide?hours=6')).then(r => r.json());
  STATE.guide = data.guide || [];
  const sel = document.getElementById('guideGroupFilter');
  if (sel) {
    const prev = sel.value;
    const grps = new Set();
    for (const ch of STATE.guide) {
      for (const g of (ch.groups || [])) grps.add(g);
    }
    sel.innerHTML = '<option value="">All Groups</option>' + [...grps].sort().map(g => `<option value="${g}">${g}</option>`).join('');
    if ([...grps].includes(prev)) sel.value = prev;
  }
  renderGuideGrid();
}

function setGuideViewMode(mode) {
  try { localStorage.setItem('ptvl_guide_view', mode); } catch (_) {}
  renderGuideGrid();
}

function renderGuideGrid() {
  const grid = document.getElementById('guideGrid');
  if (!grid) return;
  const viewSel = document.getElementById('guideViewMode');
  let viewMode = viewSel ? viewSel.value : 'cards';
  try {
    const saved = localStorage.getItem('ptvl_guide_view');
    if (saved && (saved === 'cards' || saved === 'timeline')) {
      viewMode = saved;
      if (viewSel && viewSel.value !== saved) viewSel.value = saved;
    }
  } catch (_) {}

  const gFilter = document.getElementById('guideGroupFilter')?.value || '';
  const q = (document.getElementById('guideSearch')?.value || '').trim().toLowerCase();
  grid.innerHTML = '';
  STATE.guideItems = {};

  const filteredChs = (STATE.guide || []).filter(ch => {
    if (gFilter && !(ch.groups || []).includes(gFilter)) return false;
    if (q) {
      const chMatch = `${ch.number} ${ch.name}`.toLowerCase().includes(q);
      const pMatch = (ch.programmes || []).some(p => (p.title || '').toLowerCase().includes(q));
      if (!chMatch && !pMatch) return false;
    }
    return true;
  });

  if (viewMode === 'timeline') {
    const nowSec = Math.floor(Date.now() / 1000);
    const winStart = Math.floor((nowSec - 1800) / 1800) * 1800;
    const slotCount = 13; // 6.5 hours in 30-min slots
    const winEnd = winStart + slotCount * 1800;
    const pxPerMin = 340 / 60;
    const trackWidth = slotCount * 170;

    const outer = document.createElement('div');
    outer.className = 'epg-outer';
    const table = document.createElement('div');
    table.className = 'epg-table';

    const hdrRow = document.createElement('div');
    hdrRow.className = 'epg-header-row';
    let slotsHtml = '';
    for (let i = 0; i < slotCount; i++) {
      const t = new Date((winStart + i * 1800) * 1000);
      const h12 = t.getHours() % 12 || 12;
      const mins = String(t.getMinutes()).padStart(2, '0');
      const ap = t.getHours() >= 12 ? 'PM' : 'AM';
      slotsHtml += `<div class="time-slot">${h12}:${mins} ${ap}</div>`;
    }
    hdrRow.innerHTML = `<div class="epg-corner">Channels</div><div class="time-slots-container">${slotsHtml}</div>`;
    table.appendChild(hdrRow);

    const rowsWrap = document.createElement('div');
    for (const ch of filteredChs) {
      const logo = channelLogoUrl(ch.logo, ch.name);
      const fb = channelLogoUrl('', ch.name).replace(/'/g, "\\'");
      const onErr = `retryImg(this,'${fb}',true)`;
      const row = document.createElement('div');
      row.className = 'epg-data-row';
      const blocks = (ch.programmes || []).map((p, idx) => {
        const pStart = Number(p.start || 0);
        const pStop = pStart + Number(p.duration || 0);
        if (pStop <= winStart || pStart >= winEnd) return '';
        const visStart = Math.max(pStart, winStart);
        const visStop = Math.min(pStop, winEnd);
        const leftPx = ((visStart - winStart) / 60) * pxPerMin;
        const widthPx = Math.max(24, ((visStop - visStart) / 60) * pxPerMin);
        const cls = p.unavailable ? 'epg-program unavail' : 'epg-program';
        const gidAttr = (!p.unavailable && p.genre_id) ? ` data-gid="${p.genre_id}"` : '';
        const key = `${ch.id}::${idx}`;
        STATE.guideItems[key] = {ch_id:ch.id, ch_number:ch.number, ch_name:ch.name, ch_logo:logo, ...p};
        const t0 = new Date(pStart * 1000).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'});
        const gBadge = p.genre ? ` · ${p.genre}` : '';
        return `<div class="${cls}"${gidAttr} style="left:${leftPx.toFixed(1)}px;width:${widthPx.toFixed(1)}px" onclick="onGuideClick('${key.replace(/'/g, "\\'")}')" title="${(p.plot || p.title || '').replace(/"/g, '&quot;')}"><div class="epg-t">${p.title}</div><div class="epg-pm">${t0} (${Math.round(p.duration/60)}m)${gBadge}</div></div>`;
      }).join('');
      row.innerHTML = `<div class="epg-channel-name"><img src="${logo}" alt="" loading="lazy" onerror="${onErr}"/><div class="epg-ch-label"><div class="epg-ch-num">Ch ${ch.number}</div><div class="epg-ch-title">${ch.name}</div></div></div><div class="epg-programs-container" style="width:${trackWidth}px">${blocks}</div>`;
      rowsWrap.appendChild(row);
    }
    table.appendChild(rowsWrap);

    if (nowSec >= winStart && nowSec <= winEnd) {
      const bar = document.createElement('div');
      bar.className = 'now-timebar';
      bar.style.left = (195 + ((nowSec - winStart) / 60) * pxPerMin).toFixed(1) + 'px';
      const nowDt = new Date(nowSec * 1000);
      bar.innerHTML = `<div class="now-head">${nowDt.getHours()%12||12}:${String(nowDt.getMinutes()).padStart(2,'0')}</div>`;
      table.appendChild(bar);
    }
    outer.appendChild(table);
    grid.appendChild(outer);
    return;
  }

  for (const ch of filteredChs) {
    const row = document.createElement('div');
    row.className = 'epg-row';
    const logo = channelLogoUrl(ch.logo, ch.name);
    const fb = channelLogoUrl('', ch.name).replace(/'/g, "\\'");
    const onErr = `retryImg(this,'${fb}')`;
    const cells = (ch.programmes || []).map((p, idx) => {
      const t0 = new Date(p.start * 1000).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'});
      const cls = p.unavailable ? 'epg-cell unavail' : 'epg-cell';
      const gidAttr = (!p.unavailable && p.genre_id) ? ` data-gid="${p.genre_id}"` : '';
      const key = `${ch.id}::${idx}`;
      STATE.guideItems[key] = {ch_id:ch.id, ch_number:ch.number, ch_name:ch.name, ch_logo:logo, ...p};
      const gBadge = p.genre ? ` · ${p.genre}` : '';
      return `<div class="${cls}"${gidAttr} onclick="onGuideClick('${key.replace(/'/g, "\\'")}')" title="${(p.plot || '').replace(/"/g, '&quot;')}"><div class="epg-t">${p.title}</div><div class="epg-m">${t0} (${Math.round(p.duration/60)}m)${gBadge}</div></div>`;
    }).join('');
    row.innerHTML = `<div class="epg-ch"><img class="logo-sm" src="${logo}" alt="" loading="lazy" onerror="${onErr}"/><span>${ch.number}. ${ch.name}</span></div><div class="epg-track">${cells}</div>`;
    grid.appendChild(row);
  }
}

let ACTIVE_EPG_PROG = null;
function showEpgDetMsg(txt, isErr = false) {
  const el = document.getElementById('epgDetMsg');
  el.textContent = txt;
  el.style.display = 'block';
  el.style.background = isErr ? 'rgba(231,76,60,0.22)' : 'rgba(39,174,96,0.22)';
  el.style.borderColor = isErr ? 'var(--red)' : 'var(--green)';
  el.style.color = isErr ? '#ffcfcb' : '#d4f7e0';
}

function onGuideClick(keyOrProg) {
  const p = typeof keyOrProg === 'string' ? (STATE.guideItems || {})[keyOrProg] : keyOrProg;
  if (!p) return;
  ACTIVE_EPG_PROG = p;
  const nowSec = Math.floor(Date.now() / 1000);
  const isFuture = p.start > nowSec + 60;
  const isLive = !p.unavailable && p.start <= nowSec && (p.stop || (p.start + p.duration)) > nowSec;
  const chLogo = channelLogoUrl(p.ch_logo, p.ch_name);
  document.getElementById('epgDetChLogo').src = chLogo;
  document.getElementById('epgDetChName').textContent = `${p.ch_number ? p.ch_number + '. ' : ''}${p.ch_name || ''}`;
  const stEl = document.getElementById('epgDetStatus');
  stEl.textContent = p.unavailable ? 'UNAVAILABLE' : (isLive ? 'ON NOW' : (isFuture ? 'UPCOMING' : 'ENDED'));
  const gEl = document.getElementById('epgDetGenre');
  gEl.textContent = p.genre || '';
  gEl.style.display = p.genre ? 'inline-block' : 'none';

  const thumbUrl = p.icon ? `/api/thumb?url=${encodeURIComponent(p.icon)}&fallback=${encodeURIComponent(p.ch_name || '')}` : chLogo;
  const thumbEl = document.getElementById('epgDetThumb');
  thumbEl.src = thumbUrl;
  thumbEl.onerror = () => { thumbEl.onerror = null; thumbEl.src = chLogo; };

  document.getElementById('epgDetTitle').textContent = p.title || 'Untitled';
  const meta = p.meta || {};
  const epBits = [];
  if (meta.season && meta.episode) epBits.push(`S${String(meta.season).padStart(2,'0')}E${String(meta.episode).padStart(2,'0')}`);
  if (p.subtitle) epBits.push(p.subtitle);
  const subEl = document.getElementById('epgDetSub');
  subEl.textContent = epBits.join(' · ');
  subEl.style.display = epBits.length ? 'block' : 'none';

  const t0 = new Date(p.start * 1000).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'});
  const t1 = new Date((p.stop || (p.start + p.duration)) * 1000).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'});
  const dStr = new Date(p.start * 1000).toLocaleDateString([], {weekday:'short', month:'short', day:'numeric'});
  document.getElementById('epgDetTime').textContent = `${dStr} · ${t0} - ${t1} (${Math.round((p.duration || 0) / 60)} min)`;

  const chips = [];
  if (meta.year) chips.push(String(meta.year));
  if (meta.mpaa) chips.push(String(meta.mpaa));
  if (meta.rating) chips.push(`★ ${Number(meta.rating).toFixed(1)}`);
  if (meta.studio) chips.push(String(meta.studio));
  if (meta.tagline) chips.push(String(meta.tagline));
  document.getElementById('epgDetChips').innerHTML = chips.map(c => `<span class="badge">${c}</span>`).join('');
  document.getElementById('epgDetPlot').textContent = p.plot || 'No description available.';

  document.getElementById('epgBtnPlay').style.display = (!p.unavailable && p.path) ? 'inline-block' : 'none';
  document.getElementById('epgBtnAutoTune').style.display = (!p.unavailable && isFuture) ? 'inline-block' : 'none';
  document.getElementById('epgBtnRecTimer').style.display = (!p.unavailable && isFuture) ? 'inline-block' : 'none';
  document.getElementById('epgBtnDvrNow').style.display = (!p.unavailable && p.path) ? 'inline-block' : 'none';
  document.getElementById('epgDetMsg').style.display = 'none';
  document.getElementById('epgDetailModal').classList.add('open');
}

function closeEpgDetail() {
  document.getElementById('epgDetailModal').classList.remove('open');
}

async function epgDetailTimer(ttype) {
  const p = ACTIVE_EPG_PROG;
  if (!p) return;
  const res = await fetch(apiUrl('/api/timers'), {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ type: ttype, channel_id: p.ch_id, channel_name: p.ch_name, title: p.title, path: p.path, start: p.start, duration: p.duration })
  }).then(r => r.json());
  if (res.ok) {
    showEpgDetMsg(ttype === 'watch' ? 'Auto-Tune Watch Timer scheduled!' : 'Scheduled DVR Recording added!');
    loadDvr();
    loadAll();
  } else {
    showEpgDetMsg('Could not schedule timer.', true);
  }
}

async function epgDetailRecord() {
  const p = ACTIVE_EPG_PROG;
  if (!p) return;
  const res = await fetch(apiUrl('/api/recordings'), {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      title: p.title,
      subtitle: p.subtitle || '',
      plot: p.plot || '',
      genre: p.genre || '',
      meta: p.meta || {},
      path: p.path,
      duration: p.duration,
      icon: p.icon || '',
    })
  }).then(r => r.json());
  if (res.ok) {
    showEpgDetMsg('Saved to DVR Recordings!');
    loadDvr();
    loadAll();
  } else {
    showEpgDetMsg('Could not save recording.', true);
  }
}

async function epgDetailPlay() {
  const p = ACTIVE_EPG_PROG;
  if (!p || !p.path) return;
  const res = await fetch(apiUrl('/api/play'), {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ path: p.path, channel_id: p.ch_id, title: p.title })
  }).then(r => r.json());
  if (res.ok) {
    showEpgDetMsg('Playback started on Kodi!');
  } else {
    showEpgDetMsg(res.error || 'Kodi playback unavailable outside Kodi.', true);
  }
}

function epgDetailEditChannel() {
  const p = ACTIVE_EPG_PROG;
  closeEpgDetail();
  if (!p) return;
  const ch = (STATE.channels || []).find(c => c.id === p.ch_id);
  if (ch) openEditor(ch);
}

async function loadDvr() {
  const [recs, tmrs] = await Promise.all([
    fetch(apiUrl('/api/recordings')).then(r => r.json()),
    fetch(apiUrl('/api/timers')).then(r => r.json())
  ]);
  document.getElementById('recBody').innerHTML = (recs.recordings || []).map(r =>
    `<tr><td><b>${r.title}</b></td><td><small>${r.path}</small></td><td>${r.seek || 0}s</td><td>${Math.round((r.duration||0)/60)}m</td>` +
    `<td><button class="danger" onclick="delRec('${r.id}')">Remove</button></td></tr>`
  ).join('') || '<tr><td colspan="5" style="color:var(--muted)">No DVR recordings yet.</td></tr>';

  document.getElementById('tmrBody').innerHTML = (tmrs.timers || []).map(t =>
    `<tr><td><span class="badge">${t.type}</span></td><td>${t.channel_name || t.channel_id}</td><td><b>${t.title}</b></td>` +
    `<td>${new Date(t.start * 1000).toLocaleString()}</td>` +
    `<td><button class="danger" onclick="delTmr('${t.id}')">Cancel</button></td></tr>`
  ).join('') || '<tr><td colspan="5" style="color:var(--muted)">No scheduled timers.</td></tr>';
}

async function delRec(id) {
  await withBusy('DELETING RECORDING...', async () => {
    await fetch(apiUrl('/api/recordings/' + encodeURIComponent(id)), {method:'DELETE'});
    await loadDvr();
    await loadAll();
  }, 0);
}
async function delTmr(id) {
  await withBusy('DELETING TIMER...', async () => {
    await fetch(apiUrl('/api/timers/' + encodeURIComponent(id)), {method:'DELETE'});
    await loadDvr();
    await loadAll();
  }, 0);
}

async function loadPeers() {
  const data = await fetch('/api/peers').then(r => r.json());
  STATE.peers = data.peers || [];
  renderInstanceTabs();
  const mrChk = document.getElementById('mrPeerLineupSyncChk');
  if (mrChk) mrChk.checked = !!data.peer_lineup_sync;
  document.getElementById('peerUrlInput').value = data.remote_server || '';
  const syncBadgeMap = {
    synced: ['Lineup Synced', 'var(--green)', 'var(--green)'],
    newer: ['Peer Newer', '#f5b041', '#f5b041'],
    outdated: ['Out-of-date', '#f5b041', '#f5b041'],
    outlier: ['Outlier', 'var(--muted)', 'var(--muted)'],
    offline: ['Offline', 'var(--red)', '#ff9f96']
  };
  document.getElementById('peerList').innerHTML = (data.peers || []).map(p => {
    const dotCls = (p.status === 'online') ? 'online' : ((p.status === 'offline' || p.status === 'error') ? 'offline' : 'unknown');
    const dotLbl = p.status_detail || dotCls;
    const ps = p.stats || null;
    const pvrMap = { synced: 'Synced', epg_pending: 'EPG Updating', m3u_mismatch: 'Needs Refresh', connection_error: 'PVR Offline', stale_pvr: 'Stale Guide', empty: 'No Channels', unknown: 'Unknown' };
    const statsHtml = ps ? (
      `<div class="kv-grid" style="width:100%;margin-top:6px;padding-top:8px;border-top:1px solid rgba(255,255,255,0.08)">` +
      `<div><span style="color:var(--muted);font-size:0.74rem">Channels</span><br><b>${ps.live_channels} Live</b>${ps.vod_channels ? ` <span style="color:var(--accent)">(+${ps.vod_channels} VOD)</span>` : ''}</div>` +
      `<div><span style="color:var(--muted);font-size:0.74rem">DVR / Timers</span><br><b>${ps.recordings} / ${ps.timers}</b></div>` +
      `<div><span style="color:var(--muted);font-size:0.74rem">EPG Items</span><br><b>${ps.programmes}</b></div>` +
      `<div><span style="color:var(--muted);font-size:0.74rem">RAM / DB</span><br><b>${ps.ram_kb} KB</b> / ${ps.db_kb} KB</div>` +
      `<div><span style="color:var(--muted);font-size:0.74rem">PVR Sync</span><br><b>${escHtml(pvrMap[ps.pvr_state] || ps.pvr_state)}</b> (${ps.kodi_channels} ch)</div>` +
      `<div><span style="color:var(--muted);font-size:0.74rem">Mode / Uptime</span><br><b>${ps.multiroom_client ? 'Client' : 'Primary'}</b> · ${ps.uptime_min}m</div>` +
      `</div>`
    ) : '';
    const safeUrl = escHtml(p.url || '');
    const pname = (p.name && p.name !== p.url && validHostLabel(p.name)) ? p.name : ((ps && (validHostLabel(ps.friendly_name) || validHostLabel(ps.hostname))) || '');
    const safeName = escHtml(pname || p.url || 'Peer');
    const nameHtml = pname ? `<b>${escHtml(pname)}</b> — <code>${safeUrl}</code>` : `<code>${safeUrl}</code>`;
    const isDown = (p.status === 'offline' || p.status === 'error');
    const shareBadge = isDown
      ? `<span class="badge" style="border-color:var(--red);color:#ff9f96">${escHtml(p.status_detail || 'Offline')}</span>`
      : `<span class="badge" style="border-color:${p.share_verified ? 'var(--green)' : '#f5b041'};color:${p.share_verified ? 'var(--green)' : '#f5b041'}">${p.share_verified ? 'Shared MySQL + Network Verified' : 'EPG Share Skipped: ' + escHtml(p.share_reason || 'unverified')}</span>`;
    const sb = syncBadgeMap[p.sync_status || (isDown ? 'offline' : 'outlier')] || syncBadgeMap.outlier;
    const syncBadge = `<span class="badge" style="border-color:${sb[1]};color:${sb[2]}">${sb[0]}</span>`;
    const canSyncPeer = !isDown && data.peer_lineup_sync && ps && ps.peer_lineup_sync;
    const syncBtns = canSyncPeer
      ? `<button class="sec" onclick="cloneLineupToPeers('${safeUrl}')" title="Push this box's lineup to ${safeName}">Push</button>` +
        `<button class="sec" onclick="pullLineupFromPeer('${safeUrl}')" title="Pull ${safeName}'s lineup onto this box">Pull</button>`
      : '';
    return `<div class="card" style="margin-top:8px;display:flex;flex-direction:column;gap:6px">` +
      `<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">` +
        `<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap"><span class="inst-dot ${dotCls}" title="${escHtml(dotLbl)}"></span>${nameHtml} ${shareBadge} ${syncBadge}</div>` +
        `<div style="display:flex;gap:6px;flex-wrap:wrap">${syncBtns}<button class="sec" onclick="selectInstance('${safeUrl}','${safeName}')" title="Switch Studio view to inspect or edit this peer">Inspect</button><button class="blue" ${isDown ? 'disabled style="opacity:0.45;cursor:not-allowed" ' : ''}onclick="document.getElementById('peerUrlInput').value='${safeUrl}';linkPeer()" title="Switch THIS box into Multiroom Client Mode to follow this peer">Link Direct</button></div>` +
      `</div>${statsHtml}</div>`;
  }).join('') || '<p style="color:var(--muted);font-size:0.86rem">No other LAN servers detected via UDP discovery yet.</p>';
}

async function linkPeer() {
  const url = document.getElementById('peerUrlInput').value.trim();
  if (!url) return;
  if (!confirm(`Switch THIS Kodi box into Multiroom Client Mode and follow ${url}?\n\nYour local PVR will use that server's channels instead of this box's local channels.`)) return;
  await withBusy('LINKING PEER...', async () => {
    await fetch('/api/multiroom/link', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({url})});
    await loadAll();
    await loadPeers();
  }, 0);
}

async function unlinkPeer() {
  await withBusy('UNLINKING PEER...', async () => {
    await fetch('/api/multiroom/unlink', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'});
    await loadAll();
    await loadPeers();
  }, 0);
}

async function rebuildAll() {
  await withBusy('REBUILDING GUIDE...', async () => {
    await fetch(apiUrl('/api/rebuild'), {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'});
    await loadAll();
    showToast('Guide rebuild started.', 'info');
  }, 0);
}
async function runAutotune() {
  if (!confirm(
    'Run Autotune?\\n\\n' +
    '• Scans your Kodi library (genres, studios, networks, shows, smart playlists & seasonal) and adds any missing auto-channels.\\n' +
    '• Existing channels are kept and will not be overwritten.\\n' +
    '• Note: Deleted auto-channels may be re-added starting at #1, which can share numbers with custom channels.\\n' +
    '• Rebuilds the TV guide for all channels.'
  )) return;
  await withBusy('STARTING AUTOTUNE...', async () => {
    await fetch(apiUrl('/api/autotune'), {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'});
    await loadAll();
    showToast('Autotune started.', 'info');
  }, 0);
}

async function loadCustomCss() {
  const txt = await fetch(apiUrl('/custom.css?t=' + Date.now())).then(r => r.text()).catch(() => '');
  const el = document.getElementById('customCssText');
  if (el) el.value = txt.trim() === '/* Custom PseudoTV Live Web UI CSS */' ? '' : txt;
}
function _reloadThemeLink() {
  const lk = document.getElementById('customThemeLink');
  if (lk) lk.href = '/custom.css?t=' + Date.now();
}
async function saveCustomCss() {
  const css = (document.getElementById('customCssText')?.value || '');
  await withBusy('APPLYING CUSTOM CSS...', async () => {
    await fetch(apiUrl('/api/custom-css'), {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({css})});
    _reloadThemeLink();
    showToast('Custom CSS applied.', 'success');
  }, 0);
}
async function resetCustomCss() {
  await withBusy('RESETTING CUSTOM CSS...', async () => {
    await fetch(apiUrl('/api/custom-css'), {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({css:''})});
    const el = document.getElementById('customCssText');
    if (el) el.value = '';
    _reloadThemeLink();
    showToast('Reset to default UI theme.', 'info');
  }, 0);
}

function switchHelpSub(name, btn) {
  if (!btn) btn = document.querySelector(`#helpSubTabs .inst-tab[data-sub="${name}"]`);
  document.querySelectorAll('#helpSubTabs .inst-tab').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  document.querySelectorAll('#pane-wiki .help-sub').forEach(p => { p.style.display = 'none'; });
  const pane = document.getElementById('help-sub-' + name);
  if (pane) pane.style.display = 'block';
  try { localStorage.setItem('pstvl_help_sub', name); } catch (e) {}
}

function switchSettingsSub(name, btn) {
  if (!btn) btn = document.querySelector(`#settingsSubTabs .inst-tab[data-sub="${name}"]`);
  document.querySelectorAll('#settingsSubTabs .inst-tab').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('#sys-sub-settings .set-sub').forEach(p => { p.style.display = 'none'; });
  if (btn) btn.classList.add('active');
  const pane = document.getElementById('set-sub-' + name);
  if (pane) pane.style.display = 'block';
  try { localStorage.setItem('pstvl_settings_sub', name); } catch (e) {}
  if (name === 'diag') { loadDiagLogs(); loadDiagDeadPaths(); }
}

async function loadDiagDeadPaths() {
  const cntEl = document.getElementById('diagDeadPathsCount');
  const outEl = document.getElementById('diagDeadPathsOut');
  try {
    const res = await fetch(apiUrl('/api/dead-paths')).then(r => r.json());
    const paths = res.paths || [];
    if (cntEl) cntEl.textContent = String(res.count || paths.length);
    if (outEl) outEl.textContent = paths.length ? paths.join('\\n') : 'No dead media paths (movies, episodes, or tracks) currently flagged.';
  } catch (e) {
    if (outEl) outEl.textContent = 'Failed to load dead paths: ' + e.message;
  }
}

async function clearDiagDeadPaths() {
  try {
    const res = await fetch(apiUrl('/api/dead-paths'), { method: 'DELETE' }).then(r => r.json());
    showToast(`Cleared ${res.cleared || 0} flagged dead path(s).`, 'success');
    loadDiagDeadPaths();
  } catch (e) {
    showToast('Failed to clear dead paths: ' + e.message, 'error');
  }
}

async function triggerKodiLibraryClean(media) {
  try {
    const res = await fetch(apiUrl('/api/library/clean'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ media: media, clear_dead_paths: true })
    }).then(r => r.json());
    showToast(`Started Kodi ${(res.cleaned || [media]).join(' + ')} library clean.`, 'success');
    loadDiagDeadPaths();
  } catch (e) {
    showToast('Library clean failed: ' + e.message, 'error');
  }
}

async function loadDiagLogs() {
  const mode = document.getElementById('diagLogMode')?.value || 'addon';
  const out = document.getElementById('diagLogOut');
  const meta = document.getElementById('diagLogMeta');
  if (out) out.textContent = 'Loading logs...';
  try {
    const res = await fetch(apiUrl('/api/logs?mode=' + encodeURIComponent(mode))).then(r => r.json());
    const lines = res.lines || [];
    if (meta) {
      meta.textContent = `Debug Logging: ${res.debug_enabled ? 'ON' : 'OFF'} · Showing ${lines.length} line(s)${res.log_path ? ' · ' + res.log_path : ''}`;
    }
    if (out) out.textContent = lines.length ? lines.join('\\n') : 'No matching log entries found yet.';
  } catch (e) {
    if (out) out.textContent = 'Failed to load logs: ' + e.message;
  }
}

function copyDiagLogs() {
  const txt = document.getElementById('diagLogOut')?.textContent || '';
  if (!txt) return;
  navigator.clipboard?.writeText(txt).then(() => showToast('Diagnostic logs copied.', 'success')).catch(() => showToast('Clipboard unavailable.', 'error'));
}

const SETTINGS_KEYS = [
  ['Remote_NAME', 'str'], ['User_Folder', 'str'], ['Resource_Logos', 'str'], ['Min_Days', 'int'], ['Max_Days', 'int'], ['EPG_Artwork', 'int'], ['OSD_Timer', 'int'],
  ['Enable_Autotune', 'bool'], ['Enable_Grouping', 'bool'], ['Nearest_Holiday', 'bool'], ['Build_Filler_Folders', 'bool'],
  ['Enable_PVR_RELOAD', 'bool'], ['Run_While_Playing', 'bool'], ['Clean_Recordings', 'bool'],
  ['Playback_Method', 'int'], ['Enable_Auto_Next', 'bool'], ['Idle_Timer', 'int'], ['Seek_Tolerance', 'int'], ['Seek_Threshold', 'int'],
  ['OnNext_Mode', 'int'], ['OnNext_Position_XY', 'str'], ['Replay_Percentage', 'int'], ['ChannelBug_Transparency', 'int'], ['ChannelBug_Color', 'str'], ['Channel_Bug_Position_XY', 'str'],
  ['Overlay_Enable', 'bool'], ['Enable_ChannelBug', 'bool'], ['Force_Diffuse', 'bool'], ['Enable_OnInfo', 'bool'], ['Enable_Skip_Intro', 'bool'], ['Resource_Overlays', 'str'], ['Default_Overlay', 'str'], ['Default_Overlay_Custom', 'str'], ['Overlay_Idle_BG', 'str'], ['Overlay_Idle_BG_Custom', 'str'], ['Overlay_Brightness', 'int'],
  ['Disable_Trakt', 'bool'], ['Rollback_Watched', 'bool'],
  ['Page_Limit', 'int'], ['Duration_Type', 'int'], ['Store_Duration', 'bool'], ['Store_Duration_Mode', 'int'], ['Verify_Aspect_Ratio', 'bool'], ['Store_Aspect_Mode', 'int'], ['Youtube_Cookies', 'str'],
  ['Enable_Extras', 'invbool'], ['Ignore_Specials', 'bool'], ['Enable_Strms', 'invbool'], ['Enable_3D', 'invbool'],
  ['Interleave_Set', 'int'], ['Enable_Even', 'int'], ['Enable_Even_Force_Episode', 'bool'], ['Enable_Even_Force_Random', 'bool'], ['Enable_Preroll', 'int'], ['Random_Pre_Chance', 'int'],
  ['Enable_Postroll', 'int'], ['Random_Post_Chance', 'int'], ['Enable_Midroll', 'bool'], ['Midroll_Min_Minutes', 'int'], ['Enable_Fillers', 'bool'], ['Include_Trailers_KODI', 'bool'],
  ['Resource_Bumpers', 'str'], ['Resource_Ratings', 'str'], ['Resource_Adverts', 'str'], ['Resource_Trailers', 'str'],
  ['TCP_PORT', 'int'], ['Enable_Client', 'bool'], ['Enable_ZeroConf', 'bool'], ['Enable_Peer_Lineup_Sync', 'bool'], ['Disabled_Peers', 'str'], ['Remote_M3U', 'str'], ['Remote_XMLTV', 'str'], ['Remote_GENRE', 'str'],
  ['Trakt_Client_ID', 'str'], ['Trakt_Username', 'str'], ['Allow_Artificial_Intelligence', 'bool'],
  ['Enable_Generative_Artwork', 'bool'], ['Generative_Contextual_Model', 'str'], ['Generative_Image_Model', 'str'], ['Generative_Image_Style', 'str'],
  ['Debug_Enable', 'bool'], ['Disable_Cache', 'bool'], ['Enable_File_Export', 'bool'],
];

function syncBugHexFromPicker(hex6) {
  const inp = document.getElementById('set_ChannelBug_Color');
  const pk = document.getElementById('bugColorPicker');
  const clean6 = String(hex6 || '#FFFFFF').replace('#', '').toUpperCase().slice(0, 6).padEnd(6, 'F');
  if (pk) pk.value = '#' + clean6;
  if (inp) {
    const cur = String(inp.value || '').trim().replace(/^#/, '');
    const alpha = /^[0-9a-fA-F]{8}$/.test(cur) ? cur.slice(0, 2).toUpperCase() : 'FF';
    inp.value = alpha + clean6;
  }
}

function syncBugPickerFromHex() {
  const inp = document.getElementById('set_ChannelBug_Color');
  const pk = document.getElementById('bugColorPicker');
  if (!inp || !pk) return;
  const raw = String(inp.value || '').trim().replace(/^#/, '');
  if (/^[0-9a-fA-F]{8}$/.test(raw)) pk.value = '#' + raw.slice(2);
  else if (/^[0-9a-fA-F]{6}$/.test(raw)) pk.value = '#' + raw;
}

function updateTraktLinkedUI(linked) {
  document.querySelectorAll('.trakt-link-btn').forEach(b => { b.style.display = linked ? 'none' : ''; });
  const badge = document.getElementById('traktLinkedBadge');
  if (badge) badge.style.display = linked ? 'inline-block' : 'none';
}

function toggleOpenRouterField() {
  const chk = document.getElementById('set_Allow_Artificial_Intelligence');
  const wrap = document.getElementById('openRouterKeyWrap');
  if (chk && wrap) wrap.style.display = chk.checked ? 'flex' : 'none';
}

const RESOURCE_PICKERS = [
  ['Resource_Logos', 'images', 'Select logo resource addons...'],
  ['Resource_Overlays', 'images', 'Select overlay resource addons...'],
  ['Resource_Bumpers', 'videos', 'Select bumper resource addons...'],
  ['Resource_Ratings', 'videos', 'Select rating resource addons...'],
  ['Resource_Adverts', 'videos', 'Select advert resource addons...'],
  ['Resource_Trailers', 'videos', 'Select trailer resource addons...'],
];
let _resourceAddonsCache = null;

function toggleResourceDrop(key, ev) {
  if (ev) ev.stopPropagation();
  const menu = document.getElementById('resMenu_' + key);
  const wasOpen = menu?.classList.contains('open');
  document.querySelectorAll('.ms-menu.open').forEach(m => m.classList.remove('open'));
  if (menu && !wasOpen) menu.classList.add('open');
}

function updateResourceBtnLabel(key, placeholder) {
  const btn = document.getElementById('resBtn_' + key);
  const inp = document.getElementById('set_' + key);
  if (!btn || !inp) return;
  const vals = String(inp.value || '').split('|').map(s => s.trim()).filter(Boolean);
  let label = placeholder;
  if (vals.length === 1) label = vals[0];
  else if (vals.length > 1) label = `${vals.length} selected`;
  btn.innerHTML = `<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${escHtml(label)}</span><span>▾</span>`;
}

function onResourceCheckChange(key, placeholder) {
  const menu = document.getElementById('resMenu_' + key);
  const inp = document.getElementById('set_' + key);
  if (!menu || !inp) return;
  const vals = Array.from(menu.querySelectorAll('input[type=checkbox]:checked')).map(c => c.value);
  inp.value = vals.join('|');
  updateResourceBtnLabel(key, placeholder);
  if (key === 'Resource_Overlays') {
    const ovSel = document.getElementById('set_Default_Overlay');
    const curOv = ovSel ? (ovSel.value === 'custom' ? (document.getElementById('set_Default_Overlay_Custom')?.value || '') : ovSel.value) : '';
    ensureOverlayVignetteOptions(true, inp.value).then(() => {
      populateVignetteSelect(ovSel, curOv);
      updateDefaultOverlayPreview(true);
    });
  }
}

function renderResourcePicker(key, kind, placeholder) {
  const menu = document.getElementById('resMenu_' + key);
  const inp = document.getElementById('set_' + key);
  if (!menu || !inp) return;
  const saved = String(inp.value || '').replace(/,/g, '|').split('|').map(s => s.trim()).filter(Boolean);
  const dfltList = ((_resourceAddonsCache && _resourceAddonsCache.defaults && _resourceAddonsCache.defaults[key]) || []);
  const dfltSet = new Set(dfltList);
  const list = ((_resourceAddonsCache && _resourceAddonsCache[kind]) || []).slice();
  const knownIds = new Set(list.map(a => a.id));
  for (const sid of saved) {
    if (!knownIds.has(sid)) {
      list.push({ id: sid, name: sid + ' (saved)', summary: '' });
      knownIds.add(sid);
    }
  }
  const selected = new Set(saved.length ? saved : dfltList.filter(id => knownIds.has(id)));
  if (!list.length) {
    menu.innerHTML = `<div style="color:var(--muted);font-size:0.78rem;padding:4px 2px">No installed ${kind === 'images' ? 'resource.images.*' : 'resource.videos.*'} addons found.</div>`;
  } else {
    menu.innerHTML = list.map(a => {
      const chk = selected.has(a.id) ? ' checked' : '';
      const tip = a.summary ? ` title="${escHtml(a.summary)}"` : ` title="${escHtml(a.id)}"`;
      const badges = [
        dfltSet.has(a.id) ? 'default' : '',
        a.enabled === false ? 'disabled' : '',
      ].filter(Boolean).join(', ');
      const sub = (a.name && a.name !== a.id) ? ` <span style="color:var(--muted);font-size:0.74rem">(${escHtml(a.id)}${badges ? ' · ' + badges : ''})</span>` : (badges ? ` <span style="color:var(--muted);font-size:0.74rem">(${badges})</span>` : '');
      return `<label${tip}><input type="checkbox" value="${escHtml(a.id)}"${chk} onchange="onResourceCheckChange('${key}', '${placeholder}')" /><span>${escHtml(a.name || a.id)}${sub}</span></label>`;
    }).join('');
  }
  const effCount = selected.size;
  const btn = document.getElementById('resBtn_' + key);
  if (btn && !saved.length && effCount > 0) {
    const first = Array.from(selected)[0];
    const lbl = effCount === 1 ? `${first} (default)` : `${effCount} default selected`;
    btn.innerHTML = `<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${escHtml(lbl)}</span><span>▾</span>`;
  } else {
    updateResourceBtnLabel(key, placeholder);
  }
}

function renderAllResourcePickers() {
  for (const [key, kind, ph] of RESOURCE_PICKERS) renderResourcePicker(key, kind, ph);
}

async function loadResourceAddons() {
  try {
    const res = await fetch(apiUrl('/api/resource-addons')).then(r => r.json());
    if (res && res.ok) {
      _resourceAddonsCache = { images: res.images || [], videos: res.videos || [], defaults: res.defaults || {} };
      renderAllResourcePickers();
    }
  } catch (e) {}
}

async function togglePeerLineupSync(enabled) {
  try {
    await fetch('/api/settings', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ Enable_Peer_Lineup_Sync: !!enabled })
    });
    const setChk = document.getElementById('set_Enable_Peer_Lineup_Sync');
    if (setChk) setChk.checked = !!enabled;
    showToast(`Peer Lineup Sync ${enabled ? 'enabled' : 'disabled (outlier mode)'}.`, 'success');
    await loadPeers();
  } catch (e) {
    showToast('Failed to update setting: ' + e.message, 'error');
  }
}

async function cloneLineupToPeers(peerUrl = '') {
  const st = document.getElementById('peerCloneStatus');
  setInlineBusy(st, peerUrl ? `Pushing lineup to ${peerUrl}` : 'Cloning channel lineup to online peers');
  try {
    const res = await withBusy('CLONING TO PEERS', () => fetch(apiUrl('/api/peers/clone'), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(peerUrl ? { peer_url: peerUrl } : {})
    }).then(r => r.json()));
    clearInlineBusy(st);
    if (!res.ok) {
      const msg = res.error || 'Clone failed.';
      if (st) st.textContent = msg;
      showToast(msg, 'error');
      return;
    }
    const okPeers = (res.results || []).filter(r => r.ok).map(r => r.name);
    const skipPeers = (res.results || []).filter(r => r.skipped).map(r => r.name);
    const failPeers = (res.results || []).filter(r => !r.ok && !r.skipped).map(r => r.name);
    const parts = [`Cloned ${res.channels || 0} channels to ${okPeers.length} peer(s)`];
    if (skipPeers.length) parts.push(`skipped ${skipPeers.length} outlier(s): ${skipPeers.join(', ')}`);
    if (failPeers.length) parts.push(`failed: ${failPeers.join(', ')}`);
    const msg = parts.join(' · ');
    if (st) st.textContent = msg;
    showToast(msg, failPeers.length ? 'warn' : 'success');
    await loadPeers();
  } catch (e) {
    if (st) st.textContent = 'Clone failed: ' + e.message;
    showToast('Clone failed: ' + e.message, 'error');
  }
}

async function pullLineupFromPeer(peerUrl) {
  if (!peerUrl || !confirm(`Pull channel lineup from ${peerUrl} onto THIS box?`)) return;
  const st = document.getElementById('peerCloneStatus');
  setInlineBusy(st, `Pulling lineup from ${peerUrl}`);
  try {
    const res = await withBusy('PULLING LINEUP', () => fetch(apiUrl('/api/peers/pull'), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ peer_url: peerUrl })
    }).then(r => r.json()));
    clearInlineBusy(st);
    if (!res.ok) {
      const msg = res.error || 'Pull failed.';
      if (st) st.textContent = msg;
      showToast(msg, 'error');
      return;
    }
    const msg = `Pulled ${res.updated || 0} channel(s) from ${peerUrl}.`;
    if (st) st.textContent = msg;
    showToast(msg, 'success');
    await loadAll();
    await loadPeers();
  } catch (e) {
    if (st) st.textContent = 'Pull failed: ' + e.message;
    showToast('Pull failed: ' + e.message, 'error');
  }
}

function onMultiroomPeerToggle() {
  const inp = document.getElementById('set_Disabled_Peers');
  const box = document.getElementById('multiroomPeerList');
  if (!inp || !box) return;
  const unchecked = Array.from(box.querySelectorAll('input[type=checkbox]'))
    .filter(c => !c.checked)
    .map(c => c.value.trim())
    .filter(Boolean);
  inp.value = unchecked.join('|');
}

async function loadMultiroomPeersSettings() {
  const box = document.getElementById('multiroomPeerList');
  const inp = document.getElementById('set_Disabled_Peers');
  const locBox = document.getElementById('multiroomLocalShareStatus');
  if (!box || !inp) return;
  try {
    const res = await fetch(apiUrl('/api/peers')).then(r => r.json());
    const peers = (res && res.peers) || [];
    const lp = (res && res.local_profile) || {};
    if (locBox) {
      const dbHtml = lp.central_db
        ? `<span style="color:var(--green)">MySQL: ${escHtml(lp.mysql_host || 'Configured')}</span>`
        : `<span style="color:#f5b041">MySQL: Not configured</span>`;
      const srcHtml = lp.has_network_sources
        ? `<span style="color:var(--green)">Sources: ${escHtml((lp.net_protocols || []).join(', ') || 'Network')}</span>`
        : `<span style="color:#f5b041">Sources: Local only (no network sources.xml)</span>`;
      locBox.innerHTML = `Local Checker — ${dbHtml} · ${srcHtml}`;
    }
    const trimSlash = s => String(s || '').trim().replace(new RegExp('/+$'), '');
    const disabled = new Set(String(inp.value || '').replace(/,/g, '|').split('|').map(trimSlash).filter(Boolean));
    if (!peers.length) {
      box.innerHTML = '<span style="color:var(--muted);font-size:0.82rem">No LAN peer instances discovered yet.</span>';
      return;
    }
    const reasonMap = {
      verified: 'MySQL + Sources Verified',
      local_no_mysql_db: 'Local needs shared MySQL',
      peer_no_mysql_db: 'Peer needs shared MySQL',
      local_no_network_sources: 'Local needs network sources',
      peer_no_network_sources: 'Peer needs network sources',
      mysql_host_mismatch: 'MySQL host mismatch',
      peer_offline: 'Offline / Unreachable',
    };
    box.innerHTML = peers.map(p => {
      const purl = trimSlash(p.url);
      const pname = (p.name && p.name !== purl && validHostLabel(p.name)) ? p.name : ((p.stats && (validHostLabel(p.stats.friendly_name) || validHostLabel(p.stats.hostname))) || purl);
      const chk = disabled.has(purl) ? '' : ' checked';
      const reasonTxt = reasonMap[p.share_reason] || p.share_reason || (p.share_verified ? 'MySQL + Sources Verified' : 'Needs shared MySQL');
      const badge = p.share_verified
        ? `<span class="badge" style="color:var(--green);border-color:var(--green)">${escHtml(reasonTxt)}</span>`
        : `<span class="badge" style="color:#f5b041;border-color:#f5b041">${escHtml(reasonTxt)}</span>`;
      const syncEnabled = !!(p.stats && p.stats.peer_lineup_sync);
      const syncBadge = syncEnabled
        ? `<span class="badge" style="color:var(--accent);border-color:var(--accent)">Lineup Sync ON</span>`
        : `<span class="badge" style="color:var(--muted)">Outlier (Sync OFF)</span>`;
      const urlSub = (pname !== purl) ? ` <span style="color:var(--muted);font-size:0.76rem">(${escHtml(purl)})</span>` : '';
      return `<label style="display:flex;align-items:center;gap:8px;font-size:0.84rem;text-transform:none;letter-spacing:0;color:var(--text);cursor:pointer;margin:0"><input type="checkbox" value="${escHtml(purl)}"${chk} onchange="onMultiroomPeerToggle()" style="width:auto;flex:0 0 auto" /><span><strong>${escHtml(pname)}</strong>${urlSub}</span> ${badge} ${syncBadge}</label>`;
    }).join('');
  } catch (e) {
    box.innerHTML = '<span style="color:var(--muted);font-size:0.82rem">Unable to query LAN peers.</span>';
  }
}

let _customFillersCache = {};
async function loadCustomFillers() {
  try {
    const res = await fetch('/api/fillers/custom').then(r => r.json());
    _customFillersCache = res.custom_fillers || {};
    renderCustomFillersList();
  } catch (e) {}
}

function renderCustomFillersList() {
  const box = document.getElementById('cfList');
  const cat = document.getElementById('cfCat')?.value || 'bumper';
  if (!box) return;
  const items = _customFillersCache[cat] || [];
  if (!items.length) {
    box.innerHTML = '<div style="color:var(--muted);font-size:0.8rem;padding:4px">No custom items in this category yet.</div>';
    return;
  }
  box.innerHTML = items.map((it, idx) =>
    `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:5px 8px;background:rgba(255,255,255,0.04);border-radius:6px;font-size:0.8rem">` +
    `<div style="min-width:0;overflow:hidden"><b style="color:#fff">${escHtml(it.title || 'Filler')}</b> <span style="color:var(--muted)">(${it.duration || 30}s${(it.tags && it.tags.length) ? ' · ' + escHtml(it.tags.join(', ')) : ''})</span><br><code style="font-size:0.74rem;color:var(--accent);word-break:break-all">${escHtml(it.path)}</code></div>` +
    `<button type="button" class="danger" style="padding:3px 8px;font-size:0.75rem" onclick="removeCustomFillerItem('${cat}', ${idx})">Remove</button></div>`
  ).join('');
}

async function _saveCustomFillerCategory(cat, items) {
  const res = await fetch('/api/fillers/custom', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ category: cat, items })
  }).then(r => r.json());
  if (res.custom_fillers) _customFillersCache = res.custom_fillers;
  renderCustomFillersList();
  if (res.rejected && res.rejected.length) {
    showToast(`Skipped ${res.rejected.length} local/non-Kodi path(s). Use special://, http(s)://, plugin://, smb://, or nfs://.`, 'warn');
  }
  return res;
}

async function addCustomFillerItem() {
  const cat = document.getElementById('cfCat')?.value || 'bumper';
  const title = (document.getElementById('cfTitle')?.value || '').trim();
  const path = (document.getElementById('cfPath')?.value || '').trim();
  const duration = parseInt(document.getElementById('cfDur')?.value || '30', 10) || 30;
  const tags = (document.getElementById('cfTags')?.value || '').split(',').map(s => s.trim()).filter(Boolean);
  if (!path) { showToast('Enter a playable Kodi path or URL.', 'warn'); return; }
  const next = [...(_customFillersCache[cat] || []), { title, path, duration, tags }];
  const res = await _saveCustomFillerCategory(cat, next);
  if (!res.rejected || !res.rejected.length) {
    document.getElementById('cfTitle').value = '';
    document.getElementById('cfPath').value = '';
    document.getElementById('cfTags').value = '';
    showToast(`Added custom filler to ${cat}.`, 'success');
  }
}

async function removeCustomFillerItem(cat, idx) {
  const next = (_customFillersCache[cat] || []).filter((_, i) => i !== idx);
  await _saveCustomFillerCategory(cat, next);
}

async function exportCustomFillers(allCats) {
  const cat = document.getElementById('cfCat')?.value || 'bumper';
  const payload = allCats
    ? { custom_fillers: _customFillersCache }
    : { category: cat, items: _customFillersCache[cat] || [] };
  const total = allCats
    ? Object.values(_customFillersCache).reduce((s, a) => s + (Array.isArray(a) ? a.length : 0), 0)
    : (payload.items || []).length;
  if (!total) { showToast('No custom fillers to export.', 'warn'); return; }
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = allCats ? 'pseudotv_fillers_pack.json' : `pseudotv_fillers_${cat}.json`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1500);
  showToast(`Exported ${total} filler(s).`, 'success');
}

async function importCustomFillers(input) {
  const f = input?.files?.[0];
  if (!f) return;
  try {
    const raw = JSON.parse(await f.text());
    const cat = document.getElementById('cfCat')?.value || 'bumper';
    const body = (raw && Array.isArray(raw.items))
      ? { category: raw.category || cat, items: raw.items, merge: true }
      : { custom_fillers: (raw && raw.custom_fillers) ? raw.custom_fillers : raw, merge: true };
    const res = await fetch('/api/fillers/custom', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }).then(r => r.json());
    if (res.custom_fillers) _customFillersCache = res.custom_fillers;
    renderCustomFillersList();
    if (res.rejected && res.rejected.length) {
      showToast(`Imported with ${res.rejected.length} rejected local/invalid path(s).`, 'warn');
    } else {
      showToast('Filler pack imported!', 'success');
    }
  } catch (e) {
    showToast('Invalid filler pack JSON: ' + e.message, 'error');
  } finally {
    if (input) input.value = '';
  }
}

async function loadSettings() {
  setSettingsDirty(false);
  loadCustomFillers();
  try {
    const [res] = await Promise.all([
      fetch(apiUrl('/api/settings')).then(r => r.json()),
      ensureOverlayVignetteOptions(),
    ]);
    const vals = res.settings || {};
    for (const [k, tp] of SETTINGS_KEYS) {
      const el = document.getElementById('set_' + k);
      if (!el) continue;
      if (tp === 'bool') el.checked = Boolean(vals[k]);
      else if (tp === 'invbool') el.checked = !Boolean(vals[k]);
      else el.value = (vals[k] !== undefined && vals[k] !== null) ? String(vals[k]) : '';
    }
    const defOvInit = (vals.Default_Overlay || '').toLowerCase() === 'custom'
      ? (vals.Default_Overlay_Custom || '')
      : (vals.Default_Overlay || '');
    populateVignetteSelect(document.getElementById('set_Default_Overlay'), defOvInit);
    updateDefaultOverlayPreview();
    const keyEl = document.getElementById('set_Open_Router_APIKEY');
    if (keyEl) {
      keyEl.value = '';
      keyEl.placeholder = vals.Open_Router_APIKEY_set ? '•••••••• (Saved — enter new key to replace)' : 'sk-or-v1-... (optional)';
    }
    const mdbEl = document.getElementById('set_MDBList_APIKEY');
    if (mdbEl) {
      mdbEl.value = '';
      mdbEl.placeholder = vals.MDBList_APIKEY_set ? '•••••••• (Saved — enter new key to replace)' : 'Optional — public MDBList URLs need no key';
    }
    toggleOpenRouterField();
    toggleCustomOverlayInputs();
    updateTraktLinkedUI(Boolean(vals.Trakt_Linked));
    syncBugPickerFromHex();
    renderAllResourcePickers();
    if (!_resourceAddonsCache) loadResourceAddons();
    loadMultiroomPeersSettings();
    loadYoutubeCookies();
  } catch (e) {
    showToast('Failed to load settings from instance.', 'error');
  }
}

async function loadYoutubeCookies() {
  const el = document.getElementById('ytCookieContent');
  if (!el) return;
  try {
    const res = await fetch(apiUrl('/api/youtube/cookies')).then(r => r.json());
    if (res.ok) el.value = res.content || '';
  } catch (e) {}
}

async function copyYoutubeCookies() {
  const txt = document.getElementById('ytCookieContent')?.value || '';
  if (!txt) { showToast('Nothing to copy.', 'info'); return; }
  try {
    await navigator.clipboard.writeText(txt);
    showToast('YouTube cookies copied to clipboard.', 'ok');
  } catch (e) {
    showToast('Clipboard copy failed.', 'error');
  }
}

async function pasteYoutubeCookies() {
  const el = document.getElementById('ytCookieContent');
  if (!el) return;
  try {
    const txt = await navigator.clipboard.readText();
    if (txt) {
      el.value = txt;
      showToast('Pasted from clipboard — click Save Cookie File to apply.', 'info');
    }
  } catch (e) {
    showToast('Clipboard paste blocked — paste directly into the text box (Ctrl+V).', 'info');
  }
}

async function saveYoutubeCookies() {
  const content = document.getElementById('ytCookieContent')?.value || '';
  const path = (document.getElementById('set_Youtube_Cookies')?.value || '').trim();
  const res = await fetch(apiUrl('/api/youtube/cookies'), {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content, path })
  }).then(r => r.json()).catch(() => ({ ok: false }));
  if (res.ok) showToast(`Saved YouTube cookies (${res.bytes || 0} bytes).`, 'ok');
  else showToast(res.error || 'Failed to save YouTube cookies.', 'error');
}

async function saveSettings() {
  _overlayOptionsCache = null;
  const payload = {};
  for (const [k, tp] of SETTINGS_KEYS) {
    const el = document.getElementById('set_' + k);
    if (!el) continue;
    if (tp === 'bool') payload[k] = el.checked;
    else if (tp === 'invbool') payload[k] = !el.checked;
    else if (tp === 'int') payload[k] = parseInt(el.value || '0', 10);
    else payload[k] = el.value.trim();
  }
  if (!payload.Default_Overlay) {
    payload.Default_Overlay = 'off';
    payload.Default_Overlay_Custom = '';
  } else if (payload.Default_Overlay === 'custom') {
    const customOv = (document.getElementById('set_Default_Overlay_Custom')?.value || '').trim();
    if (customOv && !isValidKodiImagePath(customOv)) {
      showToast('Custom Default Overlay must be a valid Kodi image (.png, .jpg, .gif, .webp, .bmp, .tga, .tif).', 'error');
      return;
    }
    payload.Default_Overlay = 'custom';
    payload.Default_Overlay_Custom = customOv;
  } else if (!['scanlines', 'vignette', 'mst3k', 'off'].includes(payload.Default_Overlay.toLowerCase())) {
    payload.Default_Overlay_Custom = payload.Default_Overlay;
    payload.Default_Overlay = 'custom';
  } else {
    payload.Default_Overlay_Custom = '';
  }
  if (payload.Overlay_Idle_BG === 'custom' && payload.Overlay_Idle_BG_Custom && !isValidKodiImagePath(payload.Overlay_Idle_BG_Custom)) {
    showToast('Custom Idle Background must be a valid Kodi image (.png, .jpg, .gif, .webp, .bmp, .tga, .tif).', 'error');
    return;
  }
  const keyVal = (document.getElementById('set_Open_Router_APIKEY')?.value || '').trim();
  if (keyVal) payload.Open_Router_APIKEY = keyVal;
  const mdbVal = (document.getElementById('set_MDBList_APIKEY')?.value || '').trim();
  if (mdbVal) payload.MDBList_APIKEY = mdbVal;
  await withBusy('SAVING SETTINGS...', async () => {
    const res = await fetch(apiUrl('/api/settings'), {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload)
    }).then(r => r.json());
    if (res && res.ok) {
      setSettingsDirty(false);
      showToast(`Settings saved on ${STATE.activePeerName || 'This Box'}.`, 'success');
      await loadAll();
    } else {
      showToast('Failed to save settings.', 'error');
    }
  }, 0);
}

function importJson(ev) {
  const f = ev.target.files[0];
  if (!f) return;
  const reader = new FileReader();
  reader.onload = async () => {
    await fetch('/api/import', {method:'POST', headers:{'Content-Type':'application/json'}, body:reader.result});
    loadAll();
  };
  reader.readAsText(f);
}

function importFullJson(ev) {
  const f = ev.target.files[0];
  if (!f) return;
  const reader = new FileReader();
  reader.onload = async () => {
    const res = await fetch('/api/import/full', {method:'POST', headers:{'Content-Type':'application/json'}, body:reader.result}).then(r => r.json());
    showToast(`Full Restore: ${res.channels || 0} channels, ${res.custom_seasons || 0} custom seasons, ${res.durations || 0} cached durations.`, 'success');
    loadAll();
    if (document.getElementById('pane-seasonal').classList.contains('active')) loadSeasonalMonth();
  };
  reader.readAsText(f);
}

function setSettingsDirty(dirty) {
  const btn = document.getElementById('saveSettingsBtn');
  if (!btn) return;
  btn.textContent = dirty ? 'Save Settings •' : 'Save Settings';
  btn.classList.toggle('blue', !!dirty);
}
const _sysSettingsEl = document.getElementById('sys-sub-settings');
if (_sysSettingsEl) {
  _sysSettingsEl.addEventListener('input', (ev) => { if (ev.target && ev.target.id && ev.target.id.startsWith('set_')) setSettingsDirty(true); });
  _sysSettingsEl.addEventListener('change', (ev) => { if (ev.target && ev.target.id && ev.target.id.startsWith('set_')) setSettingsDirty(true); });
}
document.addEventListener('keydown', (ev) => {
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 's') {
    const edOpen = document.getElementById('editorModal')?.classList.contains('open');
    const setOpen = document.getElementById('pane-backup')?.classList.contains('active') && document.getElementById('sys-sub-settings')?.style.display !== 'none';
    if (edOpen && typeof saveEditor === 'function') {
      ev.preventDefault();
      saveEditor();
    } else if (setOpen) {
      ev.preventDefault();
      saveSettings();
    }
    return;
  }
  const tag = (ev.target && ev.target.tagName) ? ev.target.tagName.toUpperCase() : '';
  const typing = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (ev.target && ev.target.isContentEditable);
  if (ev.key === '/' && !typing && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
    const chPane = document.getElementById('pane-channels');
    const sb = document.getElementById('searchBox');
    if (sb) {
      ev.preventDefault();
      if (!chPane?.classList.contains('active')) switchTab('channels');
      sb.focus();
      sb.select();
    }
  } else if (ev.key === 'Escape') {
    const openModal = document.querySelector('.modal.open');
    if (openModal) {
      openModal.classList.remove('open');
      return;
    }
    const sb = document.getElementById('searchBox');
    if (sb && document.activeElement === sb && sb.value) {
      sb.value = '';
      scheduleRenderChannels();
    }
  }
});

let _sseLoadTimer = null;
function scheduleLoadAll() {
  if (_sseLoadTimer) clearTimeout(_sseLoadTimer);
  _sseLoadTimer = setTimeout(() => { _sseLoadTimer = null; loadAll(); }, 400);
}
try {
  const es = new EventSource('/events');
  es.onopen = () => { STATE.localStatus = 'online'; renderInstanceTabs(); };
  es.onerror = () => { STATE.localStatus = 'offline'; renderInstanceTabs(); };
  es.onmessage = () => scheduleLoadAll();
} catch (e) {}

function setInlineBusy(el, text) {
  if (!el) return;
  el.textContent = String(text || '').replace(/[.]+$/, '');
  el.classList.add('busy-dots');
}

function clearInlineBusy(el, text) {
  if (!el) return;
  el.classList.remove('busy-dots');
  if (text !== undefined) el.textContent = text;
}

function setBusy(on, label = 'WORKING') {
  const el = document.getElementById('busy');
  if (!el) return;
  const p = el.querySelector('p');
  if (p) p.textContent = String(label || 'WORKING').replace(/[.]+$/, '');
  el.classList.toggle('hidden', !on);
}

async function withBusy(label, fn, delayMs = 1800) {
  let shown = false;
  const t = setTimeout(() => { shown = true; setBusy(true, label); }, delayMs);
  try {
    return await fn();
  } finally {
    clearTimeout(t);
    if (shown) setBusy(false);
  }
}

async function withBtnBusy(btn, busyLabel, fn, opts = {}) {
  const prevTxt = btn ? btn.textContent : '';
  const prevDisabled = btn ? btn.disabled : false;
  if (btn) {
    btn.disabled = true;
    btn.classList.add('btn-busy', 'busy-dots');
    btn.textContent = String(busyLabel || 'Working').replace(/[.]+$/, '');
  }
  try {
    return await withBusy(opts.escalateLabel || busyLabel || 'WORKING', fn, opts.delayMs ?? 1800);
  } finally {
    if (btn) {
      btn.disabled = prevDisabled;
      btn.classList.remove('btn-busy', 'busy-dots');
      btn.textContent = prevTxt || opts.fallbackText || prevTxt;
    }
  }
}
setTimeout(() => { const b = document.getElementById('busy'); if (b) b.classList.add('hidden'); }, 10000);

(async () => {
  setBusy(true, 'LOADING...');
  try {
    await loadAll();
    let savedTab = '';
    try { savedTab = localStorage.getItem('pstvl_active_tab') || ''; } catch (e) {}
    if (savedTab && savedTab !== 'channels' && !(location.hash || '').startsWith('#ch=')) {
      const tabEl = document.querySelector(`.tab[data-tab="${savedTab}"]`);
      if (tabEl) switchTab(savedTab, tabEl);
      if (savedTab === 'settings') {
        let sub = '';
        try { sub = localStorage.getItem('pstvl_settings_sub') || ''; } catch (e) {}
        if (sub) switchSettingsSub(sub);
      }
    }
    try {
      if (!localStorage.getItem('pstvl_welcomed')) openWelcomeModal();
    } catch (e) {}
  } finally {
    setBusy(false);
  }
})();

const UI_TOUR_STEPS = [
  {
    sel: '#instanceTabs',
    tab: 'channels',
    title: 'Instance / Peer Switcher Bar',
    body: 'Click any Kodi box pill here (This Box or a LAN peer) to switch the Studio view and remotely manage that box’s channels, EPG, DVR, settings, and guide rebuilds.'
  },
  {
    sel: '#pane-channels button[onclick="openEditor()"]',
    tab: 'channels',
    title: '+ New Channel',
    body: 'Build a custom channel from Kodi library folders, Smart Playlists, Dynamic XSP filters, add-ons, or streams.'
  },
  {
    sel: '#pane-channels button[onclick="openSmartPicks()"]',
    tab: 'channels',
    title: '+ Smart Picks',
    body: 'Use AI channel suggestions, Trakt/MDBList lists, or quick Kodi library picks to create themed channels in seconds.'
  },
  {
    sel: '#pane-channels button[onclick="runAutotune()"]',
    tab: 'channels',
    title: 'Autotune',
    body: 'Auto-scans your Kodi library to generate genre, network, studio, show, and seasonal channels without overwriting existing ones.'
  },
  {
    sel: '.tab[data-tab="guide"]',
    tab: 'channels',
    title: 'Live EPG Guide',
    body: 'Browse what is airing now across every channel, inspect show artwork/plots, or tune directly in Kodi.'
  },
  {
    sel: '.tab[data-tab="dvr"]',
    tab: 'channels',
    title: 'DVR & Timers',
    body: 'Manage scheduled recording timers and browse or play your recorded shows.'
  },
  {
    sel: '.tab[data-tab="seasonal"]',
    tab: 'channels',
    title: 'Seasonal Calendar',
    body: 'Browse upcoming holidays and seasons, edit or add custom seasonal events (keywords, dates, and emoji logos), and sync them with LAN peers.'
  },
  {
    sel: '.tab[data-tab="multiroom"]',
    tab: 'channels',
    title: 'Multiroom Proxy',
    body: 'Link secondary Kodi boxes to one primary server, or enable Allow Peer Lineup Sync to auto-sync channel edits across rooms.'
  },
  {
    sel: '.tab[data-tab="backup"]',
    tab: 'channels',
    title: 'Backup, Settings & Form Hints (ⓘ)',
    body: 'Export or restore full backups of your channels and settings, check system diagnostics, and hover or tap any ⓘ label in Settings or the Channel Editor for instant form hints.'
  },
  {
    sel: '.tab[data-tab="wiki"]',
    tab: 'channels',
    title: 'Help & About (Wiki)',
    body: 'Read the full user wiki right inside Channel Studio—covering channel rules, fillers, Kodi PVR tips, and Multiroom setups.'
  },
  {
    sel: '#rebuildAllBtn',
    tab: 'channels',
    title: 'Rebuild Guide',
    body: 'Re-scans sources and refreshes the live M3U & XMLTV EPG schedule pushed to Kodi PVR.'
  }
];
let _tourIdx = -1;
let _tourEl = null;

function openWelcomeModal() {
  endUiTour();
  document.getElementById('welcomeModal')?.classList.add('open');
}

function closeWelcomeModal() {
  const chk = document.getElementById('welcomeDontShowChk');
  if (!chk || chk.checked) {
    try { localStorage.setItem('pstvl_welcomed', '1'); } catch (e) {}
  }
  document.getElementById('welcomeModal')?.classList.remove('open');
}

function startUiTour() {
  closeWelcomeModal();
  _tourIdx = 0;
  _renderTourStep();
}

function endUiTour() {
  if (_tourEl) { _tourEl.classList.remove('tour-highlight'); _tourEl = null; }
  document.getElementById('uiTourTip')?.classList.remove('open');
  _tourIdx = -1;
}

function stepUiTour(delta) {
  const next = _tourIdx + delta;
  if (next < 0) return;
  if (next >= UI_TOUR_STEPS.length) {
    endUiTour();
    showToast('Tour complete! Hover any ⓘ label for form hints.', 'success');
    return;
  }
  _tourIdx = next;
  _renderTourStep();
}

function _renderTourStep() {
  if (_tourEl) { _tourEl.classList.remove('tour-highlight'); _tourEl = null; }
  const step = UI_TOUR_STEPS[_tourIdx];
  if (!step) { endUiTour(); return; }
  if (step.tab) {
    const tabEl = document.querySelector(`.tab[data-tab="${step.tab}"]`);
    if (tabEl && !tabEl.classList.contains('active')) switchTab(step.tab, tabEl);
  }
  const el = document.querySelector(step.sel);
  const tip = document.getElementById('uiTourTip');
  if (!el || !tip) { endUiTour(); return; }
  _tourEl = el;
  el.classList.add('tour-highlight');
  el.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' });
  document.getElementById('tourTipTitle').textContent = step.title;
  document.getElementById('tourTipStep').textContent = `${_tourIdx + 1} / ${UI_TOUR_STEPS.length}`;
  document.getElementById('tourTipBody').textContent = step.body;
  const prevBtn = document.getElementById('tourPrevBtn');
  const nextBtn = document.getElementById('tourNextBtn');
  if (prevBtn) prevBtn.disabled = (_tourIdx === 0);
  if (nextBtn) nextBtn.textContent = (_tourIdx === UI_TOUR_STEPS.length - 1) ? 'Finish' : 'Next';
  tip.classList.add('open');
  const rect = el.getBoundingClientRect();
  const tw = tip.offsetWidth || 320;
  const th = tip.offsetHeight || 150;
  let top = rect.bottom + 10;
  if (top + th > window.innerHeight - 12) top = Math.max(12, rect.top - th - 10);
  let left = Math.min(Math.max(12, rect.left), window.innerWidth - tw - 12);
  tip.style.top = `${Math.round(top)}px`;
  tip.style.left = `${Math.round(left)}px`;
}

document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && _tourIdx >= 0) endUiTour();
});

function showToast(msg, level = 'info', ms = 3600) {
  let stack = document.getElementById('toastStack');
  if (!stack) {
    stack = document.createElement('div');
    stack.id = 'toastStack';
    stack.className = 'toast-stack';
    document.body.appendChild(stack);
  }
  const el = document.createElement('div');
  el.className = `toast ${level}`;
  el.textContent = msg;
  stack.appendChild(el);
  setTimeout(() => el.remove(), ms);
}

let _WIKI_CACHE = { pages: [], active: '' };

function _wikiEsc(s) {
  return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

async function loadWikiIndex() {
  const nav = document.getElementById('wikiNav');
  if (_WIKI_CACHE.pages.length) {
    filterWikiList();
    return;
  }
  nav.innerHTML = '<span style="color:var(--muted);font-size:0.84rem">Loading wiki...</span>';
  try {
    const res = await fetch(apiUrl('/api/wiki')).then(r => r.json());
    _WIKI_CACHE.pages = res.pages || [];
    if (res.forum_url) document.getElementById('wikiForumLink').href = res.forum_url;
    if (res.wiki_url) document.getElementById('wikiGithubLink').href = res.wiki_url;
    if (res.repo_url) document.getElementById('wikiRepoLink').href = res.repo_url;
    filterWikiList();
    if (_WIKI_CACHE.pages.length && !_WIKI_CACHE.active) {
      let savedWiki = '';
      try { savedWiki = localStorage.getItem('pstvl_wiki_page') || ''; } catch (e) {}
      loadWikiPage(_WIKI_CACHE.pages.some(p => p.slug === savedWiki) ? savedWiki : _WIKI_CACHE.pages[0].slug);
    } else if (!_WIKI_CACHE.pages.length) {
      document.getElementById('wikiContent').innerHTML = '<p style="color:var(--muted)">No local wiki markdown files found. Use the GitHub Wiki or Kodi Forum buttons above.</p>';
    }
  } catch (e) {
    nav.innerHTML = `<span style="color:var(--red);font-size:0.84rem">Failed to load wiki: ${_wikiEsc(e.message)}</span> <button type="button" class="sec" style="margin-top:6px" onclick="_WIKI_CACHE.pages=[];loadWikiIndex()">Retry</button>`;
  }
}

function filterWikiList() {
  const nav = document.getElementById('wikiNav');
  const q = (document.getElementById('wikiSearch')?.value || '').trim().toLowerCase();
  const list = _WIKI_CACHE.pages.filter(p =>
    !q || p.title.toLowerCase().includes(q) || p.category.toLowerCase().includes(q) || (p.summary || '').toLowerCase().includes(q) || p.slug.toLowerCase().includes(q)
  );
  if (!list.length) {
    nav.innerHTML = '<span style="color:var(--muted);font-size:0.83rem">No matching wiki pages.</span>';
    return;
  }
  let html = '';
  let lastCat = '';
  for (const p of list) {
    if (p.category !== lastCat) {
      lastCat = p.category;
      html += `<div class="wiki-nav-cat">${_wikiEsc(lastCat)}</div>`;
    }
    const act = p.slug === _WIKI_CACHE.active ? ' active' : '';
    html += `<button type="button" class="wiki-nav-item${act}" onclick="loadWikiPage('${_wikiEsc(p.slug)}')"><span class="wn-t">${_wikiEsc(p.title)}</span>${p.summary ? `<span class="wn-s">${_wikiEsc(p.summary)}</span>` : ''}</button>`;
  }
  nav.innerHTML = html;
}

async function loadWikiPage(slug) {
  const box = document.getElementById('wikiContent');
  _WIKI_CACHE.active = slug;
  try { localStorage.setItem('pstvl_wiki_page', slug); } catch (e) {}
  filterWikiList();
  box.innerHTML = '<p style="color:var(--muted)">Loading page...</p>';
  try {
    const res = await fetch(apiUrl('/api/wiki?page=' + encodeURIComponent(slug))).then(r => r.json());
    if (!res.ok) {
      box.innerHTML = `<p style="color:var(--red)">${_wikiEsc(res.error || 'Page not found')}</p>`;
      return;
    }
    const pg = res.page || {};
    document.getElementById('wikiPageTitle').textContent = pg.title || slug;
    document.getElementById('wikiPageCat').textContent = pg.category || 'Docs';
    document.getElementById('wikiPageExtLink').href = pg.github_url || 'https://github.com/PseudoTV/PseudoTV_Live/wiki';
    box.innerHTML = renderWikiMarkdown(res.content || '');
    box.scrollTop = 0;
  } catch (e) {
    box.innerHTML = `<p style="color:var(--red)">Failed to load page: ${_wikiEsc(e.message)}</p>`;
  }
}

function _wikiInline(txt) {
  let s = _wikiEsc(txt);
  const codes = [];
  s = s.replace(/`([^`]+)`/g, (_, c) => {
    codes.push(`<code>${c}</code>`);
    return `@@WCODE${codes.length - 1}@@`;
  });
  s = s.replace(/\\[\\[([^\\]|]+)\\|([^\\]]+)\\]\\]/g, (_, label, target) => `<a href="#" onclick="loadWikiPage('${_wikiEsc(target.replace(/\\.md$/i, ''))}');return false">${label}</a>`);
  s = s.replace(/\\[\\[([^\\]]+)\\]\\]/g, (_, target) => `<a href="#" onclick="loadWikiPage('${_wikiEsc(target.replace(/\\.md$/i, ''))}');return false">${target}</a>`);
  s = s.replace(/\\[([^\\]]+)\\]\\(([^)]+)\\)/g, (_, label, url) => {
    if (/^[A-Za-z0-9_.-]+\\.md(#.*)?$/i.test(url)) {
      const slug = url.split('#')[0].replace(/\\.md$/i, '');
      return `<a href="#" onclick="loadWikiPage('${_wikiEsc(slug)}');return false">${label}</a>`;
    }
    if (/^https?:\\/\\//i.test(url)) {
      return `<a href="${url}" target="_blank" rel="noopener">${label}</a>`;
    }
    return label;
  });
  s = s.replace(/\\*\\*([^*]+)\\*\\*/g, '<strong>$1</strong>');
  s = s.replace(/\\*([^*]+)\\*/g, '<em>$1</em>');
  s = s.replace(/@@WCODE(\\d+)@@/g, (_, i) => codes[Number(i)] || '');
  return s;
}

function renderWikiMarkdown(md) {
  const lines = String(md || '').replace(/\\r\\n/g, '\\n').split('\\n');
  const out = [];
  let inCode = false;
  let codeBuf = [];
  let listType = '';
  let inQuote = false;
  let tblRows = [];

  const flushList = () => { if (listType) { out.push(`</${listType}>`); listType = ''; } };
  const flushQuote = () => { if (inQuote) { out.push('</blockquote>'); inQuote = false; } };
  const flushTable = () => {
    if (!tblRows.length) return;
    let h = '<table><thead><tr>' + tblRows[0].map(c => `<th>${_wikiInline(c)}</th>`).join('') + '</tr></thead><tbody>';
    for (let i = 1; i < tblRows.length; i++) {
      if (tblRows[i].every(c => /^:?-{2,}:?$/.test(c.trim()))) continue;
      h += '<tr>' + tblRows[i].map(c => `<td>${_wikiInline(c)}</td>`).join('') + '</tr>';
    }
    h += '</tbody></table>';
    out.push('<div class="tbl-wrap">' + h + '</div>');
    tblRows = [];
  };

  for (const raw of lines) {
    if (raw.trim().startsWith('```')) {
      flushList(); flushQuote(); flushTable();
      if (inCode) {
        out.push(`<pre><code>${_wikiEsc(codeBuf.join('\\n'))}</code></pre>`);
        codeBuf = [];
        inCode = false;
      } else {
        inCode = true;
      }
      continue;
    }
    if (inCode) { codeBuf.push(raw); continue; }
    const tr = raw.trim();
    if (!tr) { flushList(); flushQuote(); flushTable(); continue; }
    if (tr.startsWith('|') && tr.endsWith('|')) {
      flushList(); flushQuote();
      tblRows.push(tr.slice(1, -1).replaceAll('\\\\|', '\\x00').split('|').map(c => c.replaceAll('\\x00', '|').trim()));
      continue;
    }
    flushTable();
    if (/^---+$/.test(tr)) { flushList(); flushQuote(); out.push('<hr />'); continue; }
    const hm = tr.match(/^(#{1,4})\\s+(.+)$/);
    if (hm) {
      flushList(); flushQuote();
      const lvl = hm[1].length;
      out.push(`<h${lvl}>${_wikiInline(hm[2])}</h${lvl}>`);
      continue;
    }
    if (tr.startsWith('>')) {
      flushList();
      if (!inQuote) { out.push('<blockquote>'); inQuote = true; }
      const qtxt = tr.replace(/^>+\\s?/, '');
      out.push(`<p>${_wikiInline(qtxt)}</p>`);
      continue;
    }
    flushQuote();
    const ulm = tr.match(/^[-*]\\s+(.+)$/);
    if (ulm) {
      if (listType !== 'ul') { flushList(); out.push('<ul>'); listType = 'ul'; }
      out.push(`<li>${_wikiInline(ulm[1])}</li>`);
      continue;
    }
    const olm = tr.match(/^\\d+\\.\\s+(.+)$/);
    if (olm) {
      if (listType !== 'ol') { flushList(); out.push('<ol>'); listType = 'ol'; }
      out.push(`<li>${_wikiInline(olm[1])}</li>`);
      continue;
    }
    flushList();
    out.push(`<p>${_wikiInline(tr)}</p>`);
  }
  flushList(); flushQuote(); flushTable();
  if (inCode) out.push(`<pre><code>${_wikiEsc(codeBuf.join('\\n'))}</code></pre>`);
  return out.join('\\n');
}
</script>
</body>
</html>
"""
