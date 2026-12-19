<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="logo/cheekbar-white.svg">
    <img src="logo/cheekbar-black.svg" alt="" height="36">
  </picture>
  cheekbar
</h1>

Local disks, iCloud, Google Drive and any [rclone](https://rclone.org) remote, in one macOS menu bar item. Each row has a hamster whose cheeks fill up as the storage does.

## Install

Requires macOS 14+ and [SwiftBar](https://github.com/swiftbar/SwiftBar).

```sh
brew install --cask swiftbar
git clone https://github.com/mhxie/Cheekbar.git ~/cheekbar
make -C ~/cheekbar
ln -s ~/cheekbar/cheekbar.5m.py "<your SwiftBar plugin folder>/"
```

The `make` step builds the native hover panel with Apple's Command Line Tools. Run it again after updating `Panel.swift`, then refresh Cheekbar. Without the helper, SwiftBar shows the standard menu.

## Sources

- **Local**: every mounted, writable volume. Click a row to open it in Finder. Hover over an external volume and click **⏏** to eject its entire drive, including other volumes on that drive.
- **iCloud**: free space from `brctl quota`. Pick your plan under Settings to get a bar.
- **Google Drive**: read from Drive for desktop's local cache. No sign-in needed.
- **Everything else** (Dropbox, OneDrive, …): add it as an rclone remote.

Hover over a cloud row and click **⋯**. **Manage Account** opens Apple Account settings, Google Drive for desktop, Dropbox's connected apps page, or the rclone configuration menu. **Hide** removes the row from view. Restore it under **Settings → Show**.

For rclone remotes, **Reconnect** starts sign-in in Terminal. **Disconnect** appears when the backend supports revoking access. Cheekbar asks for confirmation because this can interrupt other apps and sync jobs using the same authorization.

## Settings

**Settings → Warn at** sets separate yellow and red thresholds for percent used. Defaults are 80% and 90%. The same thresholds apply to individual rows and section totals. For custom values, set `yellow_pct` and `warn_pct` (red) in the config file, with yellow below red.

Settings are saved to `~/.config/cheekbar/config.json`. Right-click the menu bar icon for the standard SwiftBar menu, including **Eject Disks**. Hold Option while right-clicking for SwiftBar's own items.

## License

[MIT](LICENSE)
