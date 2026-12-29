# FlowBack Chrome / Edge Manifest V3 Extension

Optional companion extension that captures non-incognito open tab titles and `http://`/`https://` URLs and sends them to the authenticated local FlowBack API (`http://127.0.0.1:8000`).

## Privacy Guarantees
- Explicitly skips Incognito / InPrivate tabs (`tab.incognito === true`).
- Skips internal browser URLs (`chrome://`, `edge://`, `about:`).
- Does **not** request `cookies`, `history`, or page-content permissions.

## Load Unpacked (Development)
1. Start the local FlowBack API: `python3 -m backend.main` and copy the printed token.
2. Open `chrome://extensions` (Chrome) or `edge://extensions` (Edge).
3. Enable **Developer mode**, click **Load unpacked**, and select this `extension/` folder.
4. Click the FlowBack extension icon, paste the Local API Token, and click **Save Token**.
