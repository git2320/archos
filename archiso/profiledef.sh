#!/usr/bin/env bash
# shellcheck disable=SC2034

flavor="${ARCHOS_FLAVOR:-xfce}"
case "$flavor" in
  xfce) desktop_name="Xfce" ;;
  cinnamon) desktop_name="Cinnamon" ;;
  *) desktop_name="$flavor" ;;
esac

iso_name="archos-$flavor"
iso_label="ARCHOS_$(date --date="@${SOURCE_DATE_EPOCH:-$(date +%s)}" +%Y%m)"
iso_publisher="ArchOS <https://github.com/git2320/archos>"
iso_application="ArchOS $desktop_name Live"
iso_version="$(date --date="@${SOURCE_DATE_EPOCH:-$(date +%s)}" +%Y.%m.%d)"
install_dir="archos"
bootmodes=('bios.syslinux'
           'uefi.systemd-boot')
pacman_conf="pacman.conf"
airootfs_image_type="erofs"
airootfs_image_tool_options=('-zlzma,109' '-E' 'ztailpacking')
file_permissions=(
  ["/etc/shadow"]="0:0:400"
  ["/etc/gshadow"]="0:0:400"
  ["/etc/sudoers.d/"]="0:0:750"
  ["/etc/sudoers.d/10-archos-live"]="0:0:440"
  ["/etc/skel/Desktop/archos-install.desktop"]="0:0:755"
  ["/usr/local/bin/archos-install"]="0:0:755"
  ["/usr/local/bin/archos-install-launcher"]="0:0:755"
  ["/usr/local/bin/archos-install-pause"]="0:0:755"
  ["/usr/local/bin/archos-trust-launchers"]="0:0:755"
  ["/usr/local/bin/archos-wifi-recover"]="0:0:755"
  ["/usr/share/archos-installer/installer"]="0:0:755"
  ["/usr/share/archos-installer/archos-bridge"]="0:0:755"
)
