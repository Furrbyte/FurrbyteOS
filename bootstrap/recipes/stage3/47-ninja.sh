#!/usr/bin/env bash
set -euo pipefail

# LFS 13.0-systemd Chapter 8.52: Ninja-1.13.2
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/_common.sh"
chroot_recipe_init "$@"

SRC="${STEP_BUILD_DIR}/ninja-1.13.2"

case "$PHASE" in
  extract)
    reset_chroot_build_dir
    tar -xf "${SOURCES_DIR}/ninja-1.13.2.tar.gz" -C "${STEP_BUILD_DIR}"
    sed -i '/int Guess/a \  int   j = 0;\n  char* jobs = getenv( "NINJAJOBS" );\n  if ( jobs != NULL ) j = atoi( jobs );\n  if ( j > 0 ) return j;\n' "${SRC}/src/ninja.cc"
    ;;
  configure)
    test -d "$SRC"
    ;;
  build)
    cd "$SRC"
    python3 configure.py --bootstrap --verbose
    ;;
  install)
    cd "$SRC"
    install -vm755 ninja /usr/bin/
    install -vDm644 misc/bash-completion /usr/share/bash-completion/completions/ninja
    install -vDm644 misc/zsh-completion /usr/share/zsh/site-functions/_ninja
    ;;
  post)
    require_executable /usr/bin/ninja
    ;;
esac
