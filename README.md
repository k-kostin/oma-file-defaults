# File Defaults

Experimental Omarchy 4.6.1 service plugin. Setup → Defaults → File Manager lists installed Folio, Flea, Strata and Nautilus. The checkmark reflects the directory MIME preference. English and Russian labels are set at registration.

![Native menu](preview.png)

## Installation

Requires stock Omarchy paths, Python 3, zenity, libnotify, xdg-utils, xdg-desktop-portal-gtk and a manager with its desktop and FileManager1 service files. Use a disposable session for this prototype. Copy the repository files to ~/.config/omarchy/plugins/kdk.file-defaults and enable the plugin in Setup → Plugins. Run:

    python3 -I ~/.config/omarchy/plugins/kdk.file-defaults/switcher.py register

Confirm the menu extension. Repeat registration after changing language. Selecting a manager asks before changing the directory MIME handler, both Hyprland file shortcuts, user FileManager1 services and Hyprland FileChooser preference. Existing shortcut overrides are superseded. Competing user service files may be removed and backed up. GTK is the fallback. Existing processes can retain old preferences until the next login.

## Restore and removal

Use Restore previous setup before removal. If interrupted, run the same helper with recover instead of register. Backups and transaction records live in ~/.local/state/kdk.file-defaults. Keep them until recovery is complete. Changed files cause rollback to stop rather than overwrite edits. Each file is replaced atomically, but concurrent non-cooperating writers can race the final check. Disable hides menu entries without reverting preferences. Run unregister before removing the plugin through Setup → Plugins.

## Testing

Run python3 -B -m unittest discover -s tests. The screenshot uses the stock menu in an isolated headless Sway session. Folio and Flea opened both portal dialogs there. Strata chooser and Nautilus remain unverified. Browser and actual Hyprland shortcut tests are pending.

MIT, subject to owner approval before publication.
