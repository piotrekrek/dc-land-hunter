#!/bin/sh
# One line about the host for the QA report `resources`: time, available memory, free swap (kB), free disk (kB).
# Run by the scheduler every 10 minutes. /proc/meminfo and the data volume show the host, also in a container.
set -eu
dir="${DCLH_DATA_DIR:-/data}/qa"
file="$dir/host_samples.csv"
mkdir -p "$dir"
mem=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
swap=$(awk '/^SwapFree:/ {print $2}' /proc/meminfo)
disk=$(df -Pk "$dir" | awk 'NR==2 {print $4}')
echo "$(date +%s),$mem,$swap,$disk" >>"$file"
# Keep about 9 days.
if [ "$(wc -l <"$file")" -gt 1500 ]; then
  tail -n 1300 "$file" >"$file.tmp" && mv "$file.tmp" "$file"
fi
