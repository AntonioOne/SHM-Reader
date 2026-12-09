#!/usr/bin/env bash
# Offline end-to-end test of the JPEG/BIN save feature, no VTD needed.
# Builds the viewer and a fake SHM producer, runs the viewer on a virtual display (Xvfb),
# clicks JPEG, clicks BIN, presses 's', then checks the files with tests/check_saves.py.
#
#   sudo apt-get install -y cmake g++ libopencv-dev xvfb xdotool fluxbox python3-opencv python3-numpy
#   tests/offline_test.sh            # formats: rgb24 rgba8 bw8 rgb16
#   tests/offline_test.sh rgb24      # one format
#
# Close any running ShmRgbViewer first (single instance). Uses SHM key 0x8130 and removes it at the end.
set -euo pipefail

cd "$(dirname "$0")/.."
FORMATS=("${@:-rgb24 rgba8 bw8 rgb16}")
FORMATS=(${FORMATS[*]})
KEY=0x8130
WORK=$(mktemp -d /tmp/shm_reader_test.XXXX)

for tool in cmake g++ Xvfb xdotool fluxbox python3; do
    command -v "$tool" >/dev/null || { echo "missing $tool, see the apt-get line at the top of this script"; exit 2; }
done

cmake -S . -B build >/dev/null && cmake --build build -j >/dev/null
g++ -std=c++14 -O2 -o "$WORK/fake_shm_writer" tests/fake_shm_writer.cpp

export DISPLAY=:97
Xvfb $DISPLAY -screen 0 1600x1200x24 >/dev/null 2>&1 & XVFB=$!
sleep 1
fluxbox >/dev/null 2>&1 & WM=$!
sleep 1
VIEWER=
cleanup() {
    [ -n "$VIEWER" ] && kill "$VIEWER" 2>/dev/null || true
    "$WORK/fake_shm_writer" --key $KEY --remove || true
    kill $WM $XVFB 2>/dev/null || true
}
trap cleanup EXIT

result=0
for fmt in "${FORMATS[@]}"; do
    echo "=== $fmt ==="
    out="$WORK/$fmt"
    mkdir -p "$out"
    "$WORK/fake_shm_writer" --key $KEY --format "$fmt" --size 640x480 --frame 42 --expected "$WORK/$fmt.expected"
    ./build/ShmRgbViewer --save-dir "$out" $KEY & VIEWER=$!
    WIN=$(timeout 15 xdotool search --sync --onlyvisible --pid $VIEWER | tail -1)
    sleep 1
    eval "$(xdotool getwindowgeometry --shell "$WIN")"
    # Buttons: [JPEG][BIN], 70x30 each, 8 px gap, 10 px from the right/bottom edge.
    xdotool mousemove --window "$WIN" $((WIDTH - 10 - 70 - 8 - 35)) $((HEIGHT - 25)) click 1; sleep 0.5
    xdotool mousemove --window "$WIN" $((WIDTH - 10 - 35)) $((HEIGHT - 25)) click 1; sleep 0.5
    xdotool windowactivate --sync "$WIN" key s; sleep 0.5
    xdotool key q; sleep 0.5
    wait $VIEWER || true
    VIEWER=

    njpg=$(ls "$out"/*.jpg 2>/dev/null | wc -l); nbin=$(ls "$out"/*.bin 2>/dev/null | wc -l)
    echo "files: $njpg jpg, $nbin bin (expected 2 + 2)"
    if [ "$njpg" -ne 2 ] || [ "$nbin" -ne 2 ]; then
        echo "FAIL $fmt: wrong number of files"; result=1; continue
    fi
    python3 tests/check_saves.py "$out" --expected "$WORK/$fmt.expected" || result=1
done

echo
if [ $result -eq 0 ]; then echo "ALL PASSED (files kept in $WORK)"; else echo "SOME TESTS FAILED (files in $WORK)"; fi
exit $result
