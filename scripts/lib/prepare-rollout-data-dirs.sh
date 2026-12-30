#!/usr/bin/env bash
# Prepare Pro rollout bind-mount roots without walking/changing existing data trees.
# Arguments: DATA_DIR APP_OWNER SHARED_GROUP. Root installs give DB mounts their
# actual container UID while regular bind roots remain tenant-owned.
vulpy_prepare_rollout_data_dirs() {
  local data_dir="${1:?DATA_DIR is required}"
  local owner="${2:?owner is required}"
  local group="${3:?group is required}"
  local old_umask directory uid gid mode service
  local directories=(
    "${data_dir}"
    "${data_dir}/matomo-db"
    "${data_dir}/matomo"
    "${data_dir}/caddy"
    "${data_dir}/caddy-config"
    "${data_dir}/medusa-static"
    "${data_dir}/payload-media"
    "${data_dir}/storefront-cache"
  )

  old_umask="$(umask)"
  umask 0002
  for directory in "${directories[@]}"; do
    install -d -m 2770 "${directory}"
    chown "${owner}:${group}" "${directory}"
    chmod 2770 "${directory}"
  done

  # postgres:16-alpine switches to the postgres account (UID 70). Redis
  # redis:7-alpine runs as UID 999. Their bind roots must be traversable by
  # those service UIDs on first boot; only the mount-root metadata is changed.
  for service in postgres redis; do
    directory="${data_dir}/${service}"
    install -d -m 2770 "${directory}"
    if [ "$(id -u)" -eq 0 ]; then
      gid="$(getent group "${group}" | cut -d: -f3)"
      if [ "${service}" = "postgres" ]; then uid=70; mode=0700; else uid=999; mode=2775; fi
      chown "${uid}:${gid}" "${directory}"
      chmod "${mode}" "${directory}"
    else
      chown "${owner}:${group}" "${directory}"
      chmod 2770 "${directory}"
    fi
  done
  umask "${old_umask}"

  # Default ACLs only on tenant-owned roots. Never add access to the Postgres
  # mount root; PostgreSQL requires it to stay private (0700).
  if command -v setfacl >/dev/null 2>&1; then
    for directory in "${directories[@]}" "${data_dir}/redis"; do
      setfacl -m "g:${group}:rwx" -d -m "g:${group}:rwx" "${directory}" 2>/dev/null || true
    done
  fi
}
