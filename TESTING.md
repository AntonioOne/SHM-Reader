# 测试方法：JPEG / BIN 保存

在 Ubuntu 上测试 ShmRgbViewer 的两种保存功能：

- **JPEG**：保存窗口里看到的画面；
- **BIN**：保存共享内存中 image 部分的原始数据。

分两步做。第一步用假数据离线测试，确认程序本身没问题；第二步接 VTD 实测。

## 0. 准备

```bash
sudo apt-get update
sudo apt-get install -y git cmake g++ libopencv-dev xvfb xdotool fluxbox python3-opencv python3-numpy
git clone https://github.com/AntonioOne/SHM-Reader.git
cd SHM-Reader
cmake -S . -B build && cmake --build build -j
```

## 1. 离线自动测试（不需要 VTD，约 1 分钟）

先关掉正在运行的 ShmRgbViewer。程序只允许运行一个实例。

```bash
chmod +x tests/offline_test.sh
tests/offline_test.sh
```

脚本会做这些事：

- 用 `tests/fake_shm_writer.cpp` 在 key `0x8130` 写入一帧 640×480 的图，帧号 42，每行末尾带填充字节；
- 在虚拟屏幕（Xvfb）上打开 viewer；
- 自动点 **JPEG**、点 **BIN**、按 `s`、按 `q`；
- 用 `tests/check_saves.py` 检查生成的文件。

依次测试 rgb24、rgba8、bw8、rgb16 四种格式。最后一行显示 `ALL PASSED` 就是通过。

每种格式都检查这几项：

| 检查项 | 通过条件 |
|---|---|
| 文件数量 | 2 个 .jpg（按钮 1 个 + `s` 1 个），2 个 .bin（按钮 1 个 + `s` 1 个） |
| BIN 内容 | 和写入共享内存的像素字节完全一致，行尾填充字节也保留 |
| BIN 大小 | 等于文件名里的 `stride × 高` |
| JPEG | 能读回，尺寸是 640×480 |
| BIN 与 JPEG 对比 | 按 viewer 的规则解码 BIN 后和 JPEG 比较，PSNR ≥ 30 dB，并识别是否翻转 |

只测一种格式时，可以运行 `tests/offline_test.sh rgb24`。

## 2. 接 VTD 实测

1. 启动 VTD 并开始出图，然后运行：
   ```bash
   rm -rf ~/captures
   ./build/ShmRgbViewer --save-dir ~/captures
   ```
2. 在每个相机窗口里点 **JPEG**、点 **BIN**，再按一次 `s`。终端每保存一次会打印一行 `Saved ...`，按钮左边会显示 `Saved JPEG/BIN frame N`，持续 2 秒。
3. 运行检查脚本，并把 BIN 还原成 PNG：
   ```bash
   python3 tests/check_saves.py ~/captures --export ~/captures/from_bin
   ```
   最后一行显示 `PASS` 就是通过。每个 BIN 的检查结果会显示 `OK` 或 `FAIL`，还会列出尺寸、格式、stride、和同一帧 JPEG 对比的 PSNR，以及画面是否翻转。
4. 人工确认以下几点：
   - JPEG 的分辨率等于原图，方向和窗口里一致，画面上没有左上角的信息文字和右下角按钮；
   - `~/captures/from_bin/*.png` 是 BIN 解码后的图像。BIN 没有经过翻转，所以和 JPEG 相比通常是上下颠倒的，这属于正常现象；
   - 用 `--no-flip` 启动后再存一次，这时 JPEG 和 BIN 的方向应该一致，检查脚本会显示 `not flipped (--no-flip)`。
5. 补充检查：
   - 用 `--scale 0.25` 打开小窗口，两个按钮要完整显示，点击要有效。保存的 JPEG 仍然是原始分辨率；
   - 用 `--jpeg-quality 50` 启动后保存，JPEG 文件应明显变小。

## BIN 文件格式

文件名格式：

`shm_<key>_frame<帧号>_<宽>x<高>_<格式名>_fmt<格式编号>_px<pixelSize>_stride<每行字节>_<时间>.bin`

文件内容是 `RDB_IMAGE_t` 之后的 `imgSize` 字节，不含头，按 VTD 的原始行序存放（通常是倒置的），行尾填充也保留。第 y 行第 x 个像素的偏移是 `y*stride + x*每像素字节`。

用 Python 读 RGB_24 格式的例子：

```python
import numpy as np, cv2
w, h, stride = 1920, 1080, 5760   # 从文件名读
raw = np.fromfile("xxx.bin", np.uint8).reshape(h, stride)[:, :w*3].reshape(h, w, 3)
cv2.imwrite("out.png", cv2.flip(cv2.cvtColor(raw, cv2.COLOR_RGB2BGR), 0))
```

其他格式（RGBA、16 位、浮点）的解码方法见 `tests/check_saves.py` 里的 `FORMATS` 表。

## 测试失败时请提供

- `check_saves.py` 的完整输出；
- 失败文件的文件名，以及终端里的 `Saved ...` / 错误信息；
- 是否用了 `--no-flip`、`--scale`。
