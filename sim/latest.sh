#!/bin/sh
# Puts the newest CrossPoint `develop` CI build into sim/*.factory.bin (the bootloader and partition table stay ours).
# Then sim/test.sh runs that build, or commit the files to refresh the nightly's images. Needs gh, signed in.
# latest.sh [RUN_ID]: a given CI run instead, e.g. a pull request's.
set -e
cd "$(dirname "$0")"
R=crosspoint-reader/crosspoint-reader
run=${1:-$(gh run list -R $R --workflow ci.yml --branch develop --event push --status success --limit 1 --json databaseId --jq '.[0].databaseId')}
[ -n "$run" ] || { echo "no successful develop build found" >&2; exit 1; }
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
for p in firmware:firmware x4pro:firmware-x4pro x4c:firmware-x4c ws397:firmware-ws397 \
  metalio_eink4:firmware-metalio_eink4 papermono:firmware-papermono sticky:firmware-sticky picco:firmware-picco \
  eego_a4:firmware-eego_a4; do
  gh run download "$run" -R $R -n "${p#*:}.bin" -D "$T/${p%%:*}" &
done
wait
for d in firmware x4pro x4c ws397 metalio_eink4 papermono sticky picco eego_a4; do
  app=$(find "$T/$d" -name '*.bin' 2>/dev/null | head -1)
  [ -n "$app" ] && [ "$(head -c 1 "$app" | od -An -tx1 | tr -d ' ')" = e9 ] || { echo "$d: no app image in run $run" >&2; exit 1; }
  { head -c 65536 "$d.factory.bin"; cat "$app"; } > "$T/$d.new"
done
for d in firmware x4pro x4c ws397 metalio_eink4 papermono sticky picco eego_a4; do cat "$T/$d.new" > "$d.factory.bin"; done
gh run view "$run" -R $R --json headSha,headBranch,url --jq '"CrossPoint \(.headBranch) \(.headSha[0:8]) \(.url)"' | tee firmware.version
