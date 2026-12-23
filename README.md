# ArchOS

ArchOS is a small, offline-installable Arch Linux live ISO built with
[archiso](https://github.com/archlinux/archiso).

- **Live sessions:** Xfce is the default live session; Cinnamon is installed
  alongside it and can be selected at the LightDM greeter.
- **Installer:** a dialog-based offline installer that installs **exactly one**
  desktop environment, either Xfce or Cinnamon, chosen by the user.
- **Kernel:** `linux-zen`, with a conservative set of performance settings
  inspired by Garuda Linux.
- **Builds:** GitHub Actions builds the ISO and publishes it as a GitHub
  Release when a `v*` tag is pushed.

Project documentation, build instructions, and release notes are expanded as
the profile is implemented.
