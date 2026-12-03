# Everyday use on Furrbyte

Furrbyte ships Firefox and Dolphin in Developer Beta 1. Use the Furrbyte Software Center for native system and desktop packages. Use KDE Discover with Flathub for desktop applications distributed as Flatpaks.

## Files and desktop tools

Update the Software Center to add its **Repository** tab. Open that tab to browse the last synchronized native catalog. Choose **Sync Repository** if the catalog is empty or out of date. Searching matches package names and descriptions.

```bash
sudo furpkg update
sudo furpkg upgrade furrbyte-pkg-gui
sudo furpkg install furrbyte-desktop-tools
```

The desktop group installs Ark for archives, KCalc for calculations, KCharSelect for Unicode characters, and Filelight for finding what takes up disk space. You can also install each tool by itself. See the [native package groups](../../packages/README.md).

## Office, PDF, video and photos

Open **Discover**, search for the application, and select the **Flathub** source on its page. Flatpak downloads the application and any shared runtime dependencies on first installation.

| Task | Application |
| --- | --- |
| Edit documents, spreadsheets and presentations | [LibreOffice](https://flathub.org/apps/org.libreoffice.LibreOffice) |
| Read and annotate PDFs | [Okular](https://flathub.org/apps/org.kde.okular) |
| Play local audio and video | [VLC](https://flathub.org/apps/org.videolan.VLC) |
| Open and browse photos | [Gwenview](https://flathub.org/apps/org.kde.gwenview) |

## Desktop release checks

- On a fresh install, find software by its display name and install it through the graphical store. Verify that native and Flatpak updates appear in their respective stores.
- Open and save a document, export it to PDF, and reopen the result. Play a local audio/video sample, open a photo, and extract an archive from Dolphin.
- Repeat the checks after reboot on a representative laptop and a VM. Record the OS image, application versions, and results.
