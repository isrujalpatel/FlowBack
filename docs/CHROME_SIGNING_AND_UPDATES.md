# Why Chrome Blocks Unsigned `.exe` Downloads & How Auto-Updates Work

## 1. Why Chrome / Windows SmartScreen Blocks Unsigned `.exe` Files
When a brand-new, **unsigned** `.exe` is downloaded directly in Chrome or run on Windows:
- **Chrome Safe Browsing** flags uncommon/unsigned executables until the file or publisher builds reputation or is signed with a trusted **Authenticode Code Signing Certificate**.
- **Windows Defender SmartScreen** shows *"Windows protected your PC"* for unsigned installers.

There is no code trick inside Python or Inno Setup that bypasses Chrome Safe Browsing or SmartScreen without real signing/reputation.

### How to Solve This Cleanly for End Users
1. **Sign `FlowBack.exe`, `flowback-service.exe`, and `FlowBackSetup.exe`** with an Authenticode certificate (for example, **Azure Trusted Signing**, a commercial OV/EV code-signing cert, or **SignPath Foundation** for open-source projects).
2. **Distribute via GitHub Releases** (`v1.0.0`, `v1.0.1`, ...) rather than temporary Actions `.zip` links.
3. **Publish the Chrome/Edge Extension** to the **Chrome Web Store** and **Microsoft Edge Add-ons** so users install with 1 click and receive automatic extension updates.

---

## 2. Automatic Release Builds When You Push to GitHub
[build-windows.yml](../.github/workflows/build-windows.yml) automatically builds `FlowBackSetup.exe`, `flowback-service.exe`, and `flowback-extension.zip` and publishes a **GitHub Release** whenever you push a version tag:

```bash
git tag v1.0.1
git push origin v1.0.1
```

- **Web Dashboard (`frontend/`):** Auto-deploys on **Vercel** on every push to `main`.
- **Cloud API (`cloud/`):** Auto-deploys on **Render** on every push to `main`.
- **Browser Extension:** Updates automatically for users once published to Chrome Web Store / Edge Add-ons.
- **Desktop `.exe` In-App Auto-Updater:** Add `tauri-plugin-updater` with your Tauri signing keypair (`TAURI_SIGNING_PRIVATE_KEY` in GitHub Secrets) so `FlowBack.exe` downloads and applies new GitHub Release installers automatically.
