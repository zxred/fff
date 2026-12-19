# Native sandbox milestone, source patch

- Upstream: Telegram Desktop v7.5.3, `2ace1e894515be4cf8c9e9c69347346404effe42`.
- Apply only `tdesktop-native-lab.patch` to a clean checkout and compile target `Telegram`
  with `-DTDESKTOP_GIFT_LAB=ON` (flag is `TDESKTOP_GIFT_LAB`). The normal
  build is unchanged by default. Do not mix in the prior WebEngine patch.
- Use only the patched binary, a disposable Windows profile, and the standalone
  local server on fixed `127.0.0.1:8765`. No app connects to Telegram or services
  payment/credential actions in this milestone. Live pricing is not implemented.
- The stock MainWindow, Qt layout system and intro styles/buttons are used directly.
  The original cloud account/domain startup, QR/SMS login, official IPC/updater and
  URL registration are not reached. The accountless native pane provides
  demo alias/PIN/login, profile editing and alias visibility, virtual balances,
  demo or normalized-snapshot catalog, purchase confirmation, inventory, logout.
  Original account/profile/card visuals and unsupported Telegram features are not
  automatically carried over. The stock-shaped settings files are under the
  designated `GiftLab/tdata-lab/native-ui` root only; authoritative demo data stays
  in local SQLite. Native UI session identity is in-memory and can be reopened
  with the same demo alias.
- The separate byte-level `GiftLabNativeCI-v1` marker is the loopback HTTP client
  identification and is used by the native validation script to prevent launching
  the official stock executable by accident.
- Local proof: patch passes `git apply --check --cached` against pinned source,
  and the C++ Qt Core/Network adapter passed localhost end-to-end manual smoke
  (expected 10000 starting Stars, rejected wrong test code, successful alias/PIN,
  fetched catalog, purchased locally, verified inventory and logged out).
  This is **not** evidence that the full Telegram target has compiled or that its
  native window has been launched successfully on Windows. The CI proof is
  authoritative for those checks.

Regenerate the patch with `python3 make-native-patch.py` from the directory above a
pinned `tdesktop` checkout. It reads pinned Git objects and does not apply the patch,
update the working tree, or fetch anything. `source/gift_lab_native` is only the
new payload, not a stand-alone desktop UI. `validation/provider-smoke.cpp` uses a
fresh sandbox database, Qt 6.8+ Core/Network and the fixed localhost port, and must
not be built as a replacement for `Telegram`.
