# Security Policy

## Supported versions

| Version | Supported |
| ------- | --------- |
| `0.9.0+mem` (MEM branch) | :white_check_mark: |
| `0.9.0+mem` older builds | :white_check_mark: (update to latest first) |
| `0.8.0+nightly` and older | :x: |

Only the current MEM branch receives fixes. If you are running an older build, update before reporting an issue.

## Reporting a vulnerability

Please **do not** open a public GitHub issue for security problems.

- Prefer [GitHub Security Advisories](https://github.com/PseudoTV/PseudoTV_Live/security/advisories) → **Report a vulnerability** (private).
- Or message a maintainer privately via [Discord](https://discord.com/channels/726310663605190662/726310664032878602) / [Bluesky](https://bsky.app/profile/pseudotv.com).

What to include:

1. Affected version (`Add-on information` in Kodi, e.g. `0.9.0+mem`).
2. Description of the issue and impact (e.g. path traversal, unauthenticated LAN endpoint, credential handling).
3. Steps to reproduce (URL, setting, or file involved).

You can expect an acknowledgement within a few days and an honest status while it is triaged. Valid reports are fixed in the next build and credited in the changelog unless you prefer to stay anonymous.

## Scope notes

- PseudoTV's HTTP server (default port `50001`) is a **LAN service**: it serves the Channel Studio UI, M3U/XMLTV feeds and logo/media files to devices on your network. Do not port-forward it to the internet.
- Never share your OpenRouter API key, Trakt tokens, or YouTube `cookies.txt` contents in issues or logs — the web UI masks these values, but pasted logs may contain them. Redact before submitting via **Submit Log**.
