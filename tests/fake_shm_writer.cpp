// Test-only producer: writes one RDB image frame into a System V shared memory segment so
// ShmRgbViewer can be tested without VTD. Rows are padded, so the BIN stride check is exercised.
//
//   fake_shm_writer [--key 0x8130] [--format rgb24|rgba8|bw8|rgb16] [--size 640x480]
//                   [--frame 42] [--expected out.bin]
//   fake_shm_writer --key 0x8130 --remove
//
// Pattern: R grows left->right, G grows top->bottom, so a wrong flip is detectable.
#include <sys/ipc.h>
#include <sys/shm.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "../rdb_shm.h"

int main(int argc, char** argv)
{
    key_t key = 0x8130;
    std::string format = "rgb24";
    int w = 640, h = 480;
    uint32_t frame = 42;
    std::string expected;
    bool remove = false;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--key" && i + 1 < argc)
            key = key_t(std::strtol(argv[++i], nullptr, 0));
        else if (a == "--format" && i + 1 < argc)
            format = argv[++i];
        else if (a == "--size" && i + 1 < argc && std::sscanf(argv[++i], "%dx%d", &w, &h) == 2)
            ;
        else if (a == "--frame" && i + 1 < argc)
            frame = uint32_t(std::strtoul(argv[++i], nullptr, 0));
        else if (a == "--expected" && i + 1 < argc)
            expected = argv[++i];
        else if (a == "--remove")
            remove = true;
        else {
            std::fprintf(stderr, "bad argument: %s\n", a.c_str());
            return 2;
        }
    }

    if (remove) {
        const int id = shmget(key, 0, 0);
        if (id >= 0)
            shmctl(id, IPC_RMID, nullptr);
        return 0;
    }

    int pixFormat, channels, bytesPerChannel;
    if (format == "rgb24")      { pixFormat = RDB_PIX_FORMAT_RGB_24; channels = 3; bytesPerChannel = 1; }
    else if (format == "rgba8") { pixFormat = RDB_PIX_FORMAT_RGBA8;  channels = 4; bytesPerChannel = 1; }
    else if (format == "bw8")   { pixFormat = RDB_PIX_FORMAT_BW_8;   channels = 1; bytesPerChannel = 1; }
    else if (format == "rgb16") { pixFormat = RDB_PIX_FORMAT_RGB16;  channels = 3; bytesPerChannel = 2; }
    else {
        std::fprintf(stderr, "unknown format %s\n", format.c_str());
        return 2;
    }

    const uint32_t stride = uint32_t(((w * channels * bytesPerChannel + 3) / 4) * 4 + 4); // padded rows
    const uint32_t imgSize = stride * uint32_t(h);
    std::vector<uint8_t> px(imgSize, 0xEE); // padding bytes keep 0xEE, must survive in the BIN
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x) {
            const unsigned r = unsigned(x * 255 / (w > 1 ? w - 1 : 1));
            const unsigned g = unsigned(y * 255 / (h > 1 ? h - 1 : 1));
            const unsigned v[4] = {r, g, 128, 255};
            uint8_t* p = px.data() + size_t(y) * stride + size_t(x) * channels * bytesPerChannel;
            for (int c = 0; c < channels; ++c) {
                const unsigned val = channels == 1 ? (r + g) / 2 : v[c];
                if (bytesPerChannel == 1) {
                    p[c] = uint8_t(val);
                } else {
                    const uint16_t s = uint16_t(val * 257);
                    std::memcpy(p + c * 2, &s, 2);
                }
            }
        }

    const uint32_t entrySize = sizeof(RDB_MSG_ENTRY_HDR_t) + sizeof(RDB_IMAGE_t) + imgSize;
    const uint32_t msgSize = sizeof(RDB_MSG_HDR_t) + entrySize;
    const uint32_t bufOffset = 256;
    const uint32_t total = bufOffset + msgSize;

    int id = shmget(key, 0, 0);
    if (id >= 0)
        shmctl(id, IPC_RMID, nullptr); // old segment may have a different size
    id = shmget(key, total, IPC_CREAT | 0666);
    if (id < 0) {
        std::perror("shmget");
        return 1;
    }
    auto* base = static_cast<uint8_t*>(shmat(id, nullptr, 0));
    if (base == reinterpret_cast<void*>(-1)) {
        std::perror("shmat");
        return 1;
    }
    std::memset(base, 0, total);

    RDB_SHM_HDR_t hdr{};
    hdr.headerSize = sizeof(hdr);
    hdr.dataSize = total;
    hdr.noBuffers = 1;
    std::memcpy(base, &hdr, sizeof(hdr));

    RDB_SHM_BUFFER_INFO_t info{};
    info.thisSize = sizeof(info);
    info.bufferSize = msgSize;
    info.offset = bufOffset;
    std::memcpy(base + sizeof(hdr), &info, sizeof(info));

    uint8_t* m = base + bufOffset;
    RDB_MSG_HDR_t msg{};
    msg.magicNo = RDB_MAGIC_NO;
    msg.headerSize = sizeof(msg);
    msg.dataSize = entrySize;
    msg.frameNo = frame;
    std::memcpy(m, &msg, sizeof(msg));
    m += sizeof(msg);

    RDB_MSG_ENTRY_HDR_t entry{};
    entry.headerSize = sizeof(entry);
    entry.dataSize = sizeof(RDB_IMAGE_t) + imgSize;
    entry.pkgId = RDB_PKG_ID_IMAGE;
    std::memcpy(m, &entry, sizeof(entry));
    m += sizeof(entry);

    RDB_IMAGE_t img{};
    img.width = uint16_t(w);
    img.height = uint16_t(h);
    img.pixelSize = uint8_t(channels * bytesPerChannel * 8);
    img.pixelFormat = uint8_t(pixFormat);
    img.imgSize = imgSize;
    std::memcpy(m, &img, sizeof(img));
    std::memcpy(m + sizeof(img), px.data(), imgSize);
    shmdt(base);

    if (!expected.empty()) {
        FILE* f = std::fopen(expected.c_str(), "wb");
        if (!f || std::fwrite(px.data(), 1, imgSize, f) != imgSize) {
            std::perror(expected.c_str());
            return 1;
        }
        std::fclose(f);
    }
    std::printf("key 0x%05x: %dx%d %s, stride %u, imgSize %u, frame %u\n", unsigned(key), w, h, format.c_str(),
                stride, imgSize, frame);
    return 0;
}
