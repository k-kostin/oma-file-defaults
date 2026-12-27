# 📁 File Defaults

Choose **Folio, Flea, Strata or Nautilus** from Omarchy’s own **Setup → Defaults** menu. One choice updates your file shortcuts, folder handler, “Show in folder” and portal file dialogs.

![Omarchy File Manager menu with Folio selected and Flea, Strata and Nautilus available](preview.png)

**No bar icon.** File Defaults is a shell service. It adds one submenu and runs a helper when needed. There’s no separate app or always-running helper.

## 1. Install

### Quick Install

Run this command in a terminal to install and enable File Defaults.

```sh
omarchy plugin add https://github.com/k-kostin/oma-file-defaults.git --enable
```

**OR**

### Install from the Omarchy menu

Press **Super + Space → Setup → Plugins → Add Plugin**. Paste this URL and confirm installation.

```text
https://github.com/k-kostin/oma-file-defaults
```

Choose **Yes** when Omarchy asks to enable the plugin. Already installed? Use **Setup → Plugins → Enable Plugin → File Defaults**.

## 2. Add the menu

On first launch, you’ll see this prompt.

> Add File Manager to Defaults? Only the menu configuration will change.

Choose **Yes**. Your current file manager stays in place until you pick one and confirm the switch.

**Upgrading from 0.1.0 or 0.1.1?** Accept the menu update to get Diagnostics. If the prompt doesn’t appear, use the registration command below. You can keep your existing restore point.

## 3. Pick your file manager

Open **Super + Space → Setup → Defaults → File Manager**.

```text
Setup
 └─ Defaults
     ├─ Browser
     ├─ Terminal
     ├─ Editor
     └─ File Manager
```

A normal entry lets you switch. **⚠** means File Defaults found the app or its desktop entry but couldn’t match all the required components. Choose that row for a diagnosis. It won’t change your settings.

**Flea standalone** works before you run `flea --default`. File Defaults reads the installer’s service definition, checks it against the desktop launcher, and registers the matching helper only after confirmation. The original definition stays in place. If you have more than one copy, the active desktop entry determines which one to use. The checkmark shows which app handles folders. It can change before running services catch up.

For example, choose **Strata** and confirm. Here’s what changes.

| When you… | What happens |
| --- | --- |
| Press **Super + Shift + F** | Strata opens your home folder |
| Press **Super + Alt + Shift + F** | Strata opens the active terminal’s working directory |
| Open a folder or choose **Show in folder** in a compatible app | Your desktop uses Strata |
| Open or save a file through the desktop portal | The portal requests Strata’s chooser when available |

**Sign out and back in** to apply everything. A previous manager can still own the D-Bus service after its last window closes. File Defaults leaves running apps alone.

Nautilus uses the GTK chooser. Other managers request GTK if their chooser descriptor or matching portal service is missing. A broken backend may still need repair. Apps with their own file dialogs can ignore portal settings.

### 🔍 Missing an app?

Open **File Manager → Diagnostics**, or run this read-only check.

```sh
python3 -I ~/.config/omarchy/plugins/kdk.file-defaults/switcher.py doctor
```

The report shows installation type, duplicate candidates, FileManager1 availability and the configured chooser preference without printing personal paths. It checks files, not running D-Bus owners. A GTK fallback requires xdg-desktop-portal-gtk.

- **Multiple installs** — check which copy your desktop entry launches. Use its matching service files.
- **Missing or mismatched** — repair the installation before switching. File Defaults won't combine a standalone launcher with another version’s helper.
### Using dotfiles

File Defaults supports **one direct file symlink** for each of these settings, including relative links, spaces and renamed targets.

| Setting | Example target |
| --- | --- |
| `~/.config/hypr/bindings.lua` | `~/.dotfiles/hypr/keys.lua` |
| `~/.config/mimeapps.list` | `~/.dotfiles/desktop/folders.list` |
| `~/.config/xdg-desktop-portal/hyprland-portals.conf` | `~/.dotfiles/desktop/portals.conf` |

Switching updates the actual dotfiles and preserves the links. If your dotfiles are in Git, expect local changes there. **Restore previous setup** writes back the original contents and permission bits.

Each link must point to a different existing regular file you own under your home directory. Linked directories, chained or broken links, hard links and links to plugin state are unsupported. Menu, service and journal files must remain regular files. Run **Diagnostics** to check your setup.

If you redirect a link, restore its previous target before rolling back, even if the new file has identical contents. To keep the new arrangement instead, choose **Use current settings** after checking the new files. For an interrupted transaction, put the original links back before running recovery.

Tested with packaged Folio and Flea, the official Flea 0.6.1 standalone layout, a user-local Strata installation and Nautilus with GTK. Flatpak, AppImage and arbitrary launcher wrappers are outside the supported layouts.

## 4. Undo a switch

Choose **File Manager → Restore previous setup** and confirm. This returns to the settings from **before your first switch**, including your custom shortcuts. Switching several times keeps that original restore point.

If another app changes a tracked file or its permissions, File Defaults stops before overwriting your edits. **Use current settings** replaces the restore action in the menu.

- To keep the external edits, choose **Use current settings** and confirm. This archives the old backup and makes the current files your new restore point. You can now switch again.
- To keep the original restore point active, cancel and undo the external edits first.

## 5. Disable or remove

- **Hide the menu** via **Setup → Plugins → Disable Plugin → File Defaults**. Your choice stays in effect.
- **Uninstall** while the plugin is enabled. To undo your changes, use **Restore previous setup** first. Then choose **File Manager → Remove menu item**, confirm, and finish with **Setup → Plugins → Remove Plugin → File Defaults**.

Removing the menu alone keeps your current settings. File Defaults remembers your choice for this installation. Reinstalling and enabling the plugin brings back the prompt if the menu is missing. If you declined on 0.1.2 or earlier, you may see one new prompt after updating.

<details>
<summary>Bring back the menu or recover an interrupted switch</summary>

If you declined the first prompt or removed the menu, enable the plugin and run

```sh
python3 -I ~/.config/omarchy/plugins/kdk.file-defaults/switcher.py register
```

If a switch was interrupted, run

```sh
python3 -I ~/.config/omarchy/plugins/kdk.file-defaults/switcher.py recover
```

Recovery checks the transaction journal before undoing writes. For external edits, use **Use current settings** instead. Check `~/.local/state/kdk.file-defaults/last-error` for diagnostics.

</details>

<details>
<summary>Requirements, backups and permissions</summary>

Tested on Omarchy 4.6.1 with Lua bindings. Requires Python 3, Zenity, libnotify, xdg-utils, xdg-desktop-portal-gtk and a supported file manager installed separately. English and Russian menu labels are set at registration.

File Defaults runs as your user. It needs no root access, credentials or network connection. Registration edits the Omarchy menu extension. A confirmed switch changes the directory association in mimeapps.list, a managed block in Hyprland bindings.lua, user FileManager1 services and the FileChooser preference in hyprland-portals.conf. The shortcut block overrides custom bindings. Recognized competing user services are backed up and removed. Unknown conflicts block the switch.

Backups, archived restore points, saved service definitions and transaction records stay under `~/.local/state/kdk.file-defaults` by default, including after uninstall. Keep them until you’re done with recovery. Restore covers file contents and permission bits. Timestamps can change. Special modes and extended attributes are unsupported. Avoid editing these files during a switch.

</details>

Thanks to [@dealenx](https://github.com/dealenx) for the [standalone Flea fix](https://github.com/k-kostin/oma-file-defaults/pull/1) and [dotfiles support](https://github.com/k-kostin/oma-file-defaults/pull/3).

[MIT license](LICENSE) · [Report a problem](https://github.com/k-kostin/oma-file-defaults/issues)
