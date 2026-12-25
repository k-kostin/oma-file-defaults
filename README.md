# File Defaults

Experimental Omarchy 4.6.1 service plugin. Setup → Defaults → File Manager lists installed Folio, Flea, Strata and Nautilus. The checkmark reflects the directory MIME preference. English and Russian labels are set at registration.

![Native menu](preview.png)

## Installation

Requires stock Omarchy paths, Python 3, zenity, libnotify, xdg-utils, xdg-desktop-portal-gtk and a manager with its desktop and FileManager1 service files. Use a disposable session for this prototype. Copy the repository files to ~/.config/omarchy/plugins/kdk.file-defaults and enable the plugin in Setup → Plugins. On first load, accept the prompt to add the menu. Declining records a local marker and suppresses future prompts. To retry or register manually, run

    python3 -I ~/.config/omarchy/plugins/kdk.file-defaults/switcher.py register

Repeat registration after changing language. Selecting a manager asks before changing the directory MIME handler, both Hyprland file shortcuts, user FileManager1 services and Hyprland FileChooser preference. Existing shortcut overrides are superseded. Recognized competing user services are backed up and removed on confirmation. Unknown conflicts block the switch. Nautilus uses GTK. Other managers request their own chooser when its descriptor advertises FileChooser, otherwise GTK. A listed GTK alternative cannot guarantee recovery if a backend crashes. The checkmark does not verify active services. Existing processes can retain old preferences until the next login.

## Restore and removal

Use Restore previous setup before removal. If interrupted, run the same helper with recover instead of register. Backups and transaction records live in ~/.local/state/kdk.file-defaults. Keep them until recovery is complete. See last-error there for local diagnostics. Restore covers file contents and permission bits, not timestamps. Files with extended attributes or special modes are unsupported. Changed files cause rollback to stop rather than overwrite edits. Each file is replaced atomically, but concurrent non-cooperating writers can race the final check. Disable hides menu entries without reverting preferences. Run unregister before removing the plugin through Setup → Plugins.

## Testing

Run python3 -B -m unittest discover -s tests. The screenshot uses the stock menu in an isolated headless Sway session. Isolated tests exercised Folio, Flea, Strata and an unpacked Nautilus with GTK, plus Chromium Show in folder with Folio. The service prompt was tested with an injected manifest. Full Omarchy enable/disable, physical Hyprland shortcuts and a fresh desktop login still need verification.

MIT, subject to owner approval before publication.
