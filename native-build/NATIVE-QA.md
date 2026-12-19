# Windows-native acceptance gate

Do not run the stock Telegram executable as a preflight. The workflow can compile it without launching it. Run the following only on the patched original `Telegram` target with the compile-time Gift Lab branch enabled. Do not substitute the portable browser preview, Qt/WebEngine shell, an API-only harness, or a separately constructed app. The script first verifies AMD64 PE and the compile-time binary marker `GiftLabNativeCI-v1` before starting the process.

Use a disposable Windows VM with an interactive desktop. Keep the existing backend project at a path containing `run.py`. The current compiled client selects literal `127.0.0.1:8765`; the script starts and terminates the real Python sandbox at that port, using a fresh `tdata-lab` and copied environment. The backend's built-in stock-shaped profile is not needed. Windows PowerShell 5.1 is intentionally used for the Microsoft UI Automation / Windows Forms assemblies:

```powershell
powershell.exe -NoProfile -File upstream/native-build/smoke-native.ps1 -Exe .\out\Release\Telegram.exe -ProjectRoot . -Proof .\smoke-native.json -MustBlockExternalEgress
```

The optional firewall flag should be used in disposable administrative CI. It blocks other outbound traffic for that exact executable during the smoke, then removes only its own rule. It is not a trace proving the executable never *attempts* a blocked request. Source review separately confirms the intended provider reaches only literal loopback, disables proxy/redirects and has no production login fallback. If no admin / firewall profiles are disabled, the guarded test stops; a manual unguarded run must be recorded with that limitation.

The test uses the real native process and automation controls, not synthetic in-process API calls to imitate success. Login by the UI uses a generated test-only alias and the public test PIN `890909`; the API independently checks the same profile. A native UI purchase must be found in the local inventory, with an exact one-time debit and ledger entry. A fake official-storage directory is created under a temporary profile; its sentinel must not change, and the isolated working directory must not acquire `tdata`. This is not a machine-wide file-I/O trace or a test of a real user profile.

Do not publish the EXE as tested if the runner has no interactive desktop, the accessibility provider exposes no usable controls, the process exits, or actual native purchase is not connected. Archive the JSON proof for any failed/missing step instead. Offer a manual pass on a disposable Windows test computer without asking for official Telegram credentials.

## Manual follow-up on the same hashed EXE

- Launch with no internet; the sandbox-labelled window and local backend should work. Do not use any real phone number or Telegram code.
- Enter an incorrect local PIN, confirm the view remains locked, then use `890909`.
- Open the profile and verify the shown test alias, virtual Stars, Gram, and level. If privacy settings are implemented, verify hidden vs public alias with a second test user.
- Buy the first available demo gift from its visible local confirmation flow. Compare resulting inventory and balance, then restart and reopen the same lab data root. No real Telegram account, gift or balance should be touched.
- Stop the localhost service while the client is open. It should report an unavailable local service, not attempt a live sign-in or a online checkout.
- Keep the reusable GitHub proof separate from user profiles, screenshots with identifying data, and release archives.
