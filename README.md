# ShmRgbViewer

Real-time, strictly read-only viewer for VTD RDB image shared memory.

- Monitors all System V shared memory keys `0x8100`–`0x81ff` (every 0.5 s via `/proc/sysvipc/shm`).
- Opens one window per segment that carries RDB images (`RDB_PKG_ID_IMAGE`), closes it when the
  segment disappears or is recreated.
- Attaches with `SHM_RDONLY`: buffer flags (LOCK / TC / IG) are never modified. Locked buffers are
  skipped and torn copies are discarded.
- Standalone: does not depend on VTD headers or libraries (see `rdb_shm.h`).
- Single instance; `--stop` stops a running instance (see below).

## Build

Requires OpenCV 4 (core, imgproc, imgcodecs, highgui).

```bash
cmake -S . -B build
cmake --build build
```

## Run

```bash
./build/ShmRgbViewer                       # all keys 0x8100-0x81ff
./build/ShmRgbViewer 0x08130 0x08142       # only these keys
./build/ShmRgbViewer --range 0x8100 0x82ff # custom key range
./build/ShmRgbViewer --scale 0.5 --no-flip
./build/ShmRgbViewer --save-dir ~/captures  # where saved .jpg/.bin files go
./build/ShmRgbViewer --jpeg-quality 90      # JPEG quality 1-100 (default 95)
./build/ShmRgbViewer --yuyv 0x8133 0x8131 0x8133  # decode 0x8133 as YUYV422
./build/ShmRgbViewer --label 0x8131="01 RGB" --label 0x8132="02 Flip" --tile 0x8131 0x8132
```

- `--yuyv <key>` (repeatable): decode that key's image bytes as YUYV422 (Y0 U Y1 V) instead of using the
  RDB pixel format. Use it when the IG packs YUYV into an RGB8/RGBA8 container (e.g. a post-processing
  step with a `(W/2) x H` GL_RGBA8 RTT): the image height is the container height and the width is
  `imgSize / (2 * height)`. Saved JPEGs are the decoded picture, saved BINs the YUYV bytes.
- `--label <key>=<text>` (repeatable): text shown in the window title and the info line.
- `--tile`: place the windows side by side (4 per row, in the order of the keys on the command line).

Keys: `q`/`ESC` quit, `f` toggle vertical flip, `j` / `b` / `s` save JPEG / BIN / both for every window.

### Saving images

Every window has two buttons in its bottom-right corner (kept away from the top-right, where
ShmFrameTagger draws its counter):

| Button | Key | Writes |
|---|---|---|
| **JPEG** | `j` | The displayed frame: full resolution, flipped as shown, **without** the info text and buttons. |
| **BIN** | `b` | The image bytes exactly as in shared memory: the `imgSize` bytes that follow `RDB_IMAGE_t`, not flipped, not converted, row padding kept. No header. |

`s` writes both. File names (repeated saves never overwrite):

- `shm_<key>_frame<VTD frame>_<YYYYmmdd_HHMMSS_mmm>.jpg`
- `shm_<key>_frame<VTD frame>_<W>x<H>_<format>_fmt<id>_px<pixelSize>_stride<bytes>_<YYYYmmdd_HHMMSS_mmm>.bin`

`<format>`/`fmt<id>` are the RDB pixel format, `px` is `pixelSize` from `RDB_IMAGE_t` and `stride` is
`imgSize / height`, which is what you need to reload the .bin in another tool. The JPEG and BIN of one
press of `s` come from the same frame.

Files are written to `--save-dir <dir>` (default: the current directory; created if missing). The path is
printed in the terminal and "Saved JPEG/BIN frame N" is shown next to the buttons for 2 s.

How to test this (offline with a fake producer, and with VTD): see [TESTING.md](TESTING.md).

### Starting and stopping

- Stop: `q`/`ESC` in a window, Ctrl+C in the terminal, or `./build/ShmRgbViewer --stop`
  (works when it runs in the background; use `sudo` if it was started as root).
- Only one instance runs at a time (lock file `/tmp/ShmRgbViewer.lock`): starting it again stops
  the running instance first. An instance owned by another user is reported instead.
A window closed by hand reopens with the next new frame; use `q` to quit.

## VTD side

The IG must write images to SHM, e.g. in the IG config:

```xml
<RDBInterface name="MyRDBInterface" printDebugInfo="0" ignoreShmFlags="1">
    <ShmLayoutImage key="0x08130" />
</RDBInterface>
...
<Readback readbackThreadAffinity="3" synchronized="1" rdbInterface="MyRDBInterface">
    <Image outputSlot="color"/>
</Readback>
```

`ignoreShmFlags="1"` is needed because this viewer never clears the TC flag; otherwise the IG
stops after filling both buffers.

Images are read back from OpenGL bottom-up, hence the default vertical flip.
