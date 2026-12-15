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
ln -s ~/cheekbar/cheekbar.5m.py "<your SwiftBar plugin folder>/"
```

## Sources

- **Local**: every mounted, writable volume. Click a row to open it.
- **iCloud**: free space from `brctl quota`. Pick your plan under Settings to get a bar.
- **Google Drive**: read from Drive for desktop's local cache. No sign-in needed.
- **Everything else** (Dropbox, OneDrive, …): add it as an rclone remote.

## Settings

Everything is in the Settings submenu and saved to `~/.config/cheekbar/config.json`. Option-click the icon for SwiftBar's own items.

## License

[MIT](LICENSE)
