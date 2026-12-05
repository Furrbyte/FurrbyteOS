#!/usr/bin/env bash
# Add the power-management integration from the extracted NVIDIA 580.196.11
# driver to the nvidia-utils package before signing it.
set -euo pipefail

source_dir=$(realpath "${1:?Expected extracted NVIDIA driver directory}")
stage=$(realpath "${2:?Expected nvidia-utils staging directory}")
cd "$source_dir/systemd"
sha256sum --check <<'SUMS'
536d3687a21eebfdffac553eb1e562402ba2b9f124e651f348d177b4d0d68414  nvidia-sleep.sh
32eedd14a54ea85c46afd4f0be48cbeb64be4bb9a42f824fd3007541e262a6f2  system-sleep/nvidia
7b0b3ce73fc6e24912d9735fc5fca7ea884031ba9838baa497f4b7a5f7f113a4  system/nvidia-suspend.service
5e5c6f241d63af12633c9c3e1a84241c09f5873b8c28885bda184cfb418bf0ad  system/nvidia-hibernate.service
070a2fcd9d48d5adb8b9afd8df882cde5739f4f897c74c96e4e2fcee55f7584d  system/nvidia-suspend-then-hibernate.service
fbfce6b183c3c922c79b55051b84950cb3bd18c47ace17888403e2c3374049d8  system/nvidia-resume.service
SUMS

units=$stage/usr/lib/systemd/system
install -Dm755 nvidia-sleep.sh "$stage/usr/bin/nvidia-sleep.sh"
install -Dm755 system-sleep/nvidia "$stage/usr/lib/systemd/system-sleep/nvidia"
install -Dm644 system/nvidia-resume.service "$units/nvidia-resume.service"
for action in suspend hibernate suspend-then-hibernate; do
    install -Dm644 "system/nvidia-$action.service" "$units/nvidia-$action.service"
    wants="$units/systemd-$action.service.wants"
    mkdir -p "$wants"
    ln -sfn "../nvidia-$action.service" "$wants/nvidia-$action.service"
    ln -sfn ../nvidia-resume.service "$wants/nvidia-resume.service"
done
