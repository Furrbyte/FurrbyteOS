# Everyday use on Furrbyte

Furrbyte ships Firefox and Dolphin in Developer Beta 1. Use the Furrbyte Software Center for native system and desktop packages. Use KDE Discover with Flathub for desktop applications distributed as Flatpaks.

## Files and desktop tools

On a fresh Beta 1 installation, choose **Update System** in the Software Center and reopen it to get the **Repository** tab. The updated center pulls in the Mesa release it needs. Open the **Repository** tab to browse the last synchronized native catalog. Choose **Sync Repository** if the catalog is empty or out of date. Searching matches package names and descriptions.

```bash
sudo furpkg update
sudo furpkg upgrade furrbyte-pkg-gui
sudo furpkg install furrbyte-desktop-tools
```

The desktop group installs Ark for archives, KCalc for calculations, KCharSelect for Unicode characters, and Filelight for finding what takes up disk space. You can also install each tool by itself. See the [native package groups](../../packages/README.md).

In Dolphin, right-click a ZIP and choose **Extract → Extract here**. Use **Check Updates** in the Software Center for native packages.

## Office, PDF, video and photos

Open **Discover**, search for the application, and select the **Flathub** source on its page. Flatpak downloads the application and any shared runtime dependencies on first installation.

Open **Updates** in Discover for installed Flatpaks. In Writer, save the editable copy as an ODT, then use **Export Directly as PDF** in the toolbar.

| Task | Application |
| --- | --- |
| Edit documents, spreadsheets and presentations | [LibreOffice](https://flathub.org/apps/org.libreoffice.LibreOffice) |
| Read and annotate PDFs | [Okular](https://flathub.org/apps/org.kde.okular) |
| Play local audio and video | [VLC](https://flathub.org/apps/org.videolan.VLC) |
| Open and browse photos | [Gwenview](https://flathub.org/apps/org.kde.gwenview) |

## SSH access from another computer

On the Furrbyte machine that should accept connections, run:

```sh
sudo furpkg update
sudo furpkg install openssh-server
install -d -m 700 ~/.ssh
touch ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys
cat /path/to/client-key.pub >> ~/.ssh/authorized_keys
sudo systemctl enable --now sshd.service
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

Replace `/path/to/client-key.pub` with the public key from the connecting computer. Run the key setup as the user who will receive the login. The server accepts public-key logins for ordinary users. For outgoing SSH or SFTP connections alone, install `openssh-client`.

For a test on a trusted LAN with the Everyday firewall profile active, allow the connecting computer's LAN IPv4 address. Replace the example address with that computer's address.

```sh
sudo nft add rule inet furrbyte_filter input ip saddr 192.0.2.10 tcp dport 22 ct state new accept
whoami
ip -br -4 addr
```

This rule lasts until the firewall profile reloads or the machine reboots. From the connecting computer, run `ssh -i /path/to/client-key USER@LAPTOP_IP` and compare the host fingerprint on first login. To end access, run `sudo systemctl disable --now sshd.service` on the laptop.

## Desktop release checks

- On a fresh install, find software by its display name and install it through the graphical store. Verify that native and Flatpak updates appear in their respective stores.
- Open and save a document, export it to PDF, and reopen the result. Play a local audio/video sample, open a photo, and extract an archive from Dolphin.
- Repeat the checks after reboot on a representative laptop and a VM. Record the OS image, application versions, and results.

### Developer Beta 1 results, 2026-12-03

QEMU ran an installed copy of `furrbyte-developer-beta1-x86_64.iso` (SHA-256 `49ff84c2ca51aa2e4e20028a06f5cb8ad6bcb784791d76112a2b4cd30cbd6d2d`) with UEFI, LUKS2, Btrfs and Plasma Wayland.

| Workflow | Installed QEMU result |
| --- | --- |
| Native search and install | Searched for “archive manager” and installed `furrbyte-desktop-tools 1.0-2` from the Software Center. Ark, Filelight, KCalc and KCharSelect were installed at `26.08.3-2`. |
| Native updates | Checked and applied signed updates from TUF v64 in the Software Center. After reboot, Software Center `0.1.0-6` reported all installed native packages up to date. A separate boot with the original Beta 1 Mesa confirmed the updated center pulls in Mesa `26.3.1-3` automatically. |
| Flatpak install and updates | Installed VLC `3.0.24` and LibreOffice `26.8.3.1` from Flathub through Discover. Installed Gwenview and Okular `26.08.3` from Flathub with Flatpak. Discover applied an update for a disposable Flatpak test app. After reboot, the updated revision was still installed and Discover reported **Up to date**. |
| Documents and PDF | Saved an ODT and exported a PDF in Writer. Reopened the PDF in Okular after reboot. Writer offered recovery when rebooted with the document open, and the saved file checksum matched. After closing Writer and rebooting again, the ODT opened directly. |
| Video and photo | Played a local MP4 in VLC with both audio channels active on the virtual output. Opened a PNG in Gwenview. Both checks passed again after reboot. |
| Archive | Used Dolphin's **Extract here** action before and after reboot. The extracted file matched the original byte for byte. |

### ASUS TUF Gaming F17 FX707ZC4, 2026-12-05 to 2026-12-06

A private KWin virtual display on the laptop kept the test windows and test Flatpak installation separate from the user's session.

| Workflow | Result on the installed ASUS |
| --- | --- |
| Discover and photos | Installed Gwenview 26.08.3 with Discover's **Install from Flathub (user)** button. Gwenview opened the 480 × 270 test PNG. |
| Documents | LibreOffice 26.8.3.1 saved a Writer document as ODT and exported that ODT to PDF in headless mode. Okular 26.08.3 displayed the expected text on the page. |
| Video | VLC 3.0.24 decoded MPEG-4 video and AAC audio to the end of the MP4. Video used the private XWayland display and audio used a dummy output. Speaker output was outside this check. |
| Archive | With Ark 26.08.3 from the signed Furrbyte package loaded in the private session, Dolphin's **Extract → Extract here** unpacked a ZIP beside the archive. The original ZIP stayed in place and the extracted file matched the reference byte for byte (`cmp` and SHA-256). |

The installed system ran Plasma Wayland on Btrfs with a working Wi-Fi connection. With the NVIDIA 580.196.11 open kernel module and video memory preservation enabled, the kernel logged a missing NVIDIA procfs suspend operation on PCI device `0000:01:00.0`.

Upgrading `nvidia-utils` from release 4 to 5 installed the upstream power-management helpers. A timed systemd suspend in `s2idle` mode completed, the RTC woke the laptop, and the NVIDIA resume unit finished successfully. SSH over Wi-Fi was reachable again. Systemd reported the existing AmneziaWG tunnel active after wake.

An isolated IPv4 split-route test with `amneziawg-tools 3.1.20260812-3` added a route to table 51820. Kernel release 6 rejected the nftables connection-mark rules. After the laptop rebooted on `furrbyte-linux-kernel 6.18.66-7`, the same test installed both mark rules, verified the route and removed the test interface. The NVIDIA modules loaded and SSH over Wi-Fi worked after reboot.

QEMU also verified the release 7 initramfs could unlock a disposable LUKS2 volume and switch to its Btrfs root. Run `bash tests/boot/check-awg-netfilter.sh BZIMAGE FURRBYTE_ROOTFS` on a Linux builder with QEMU and cpio to test connection marks and IPv4/IPv6 FIB lookups against another kernel.
