#!/usr/bin/env python3
"""melonDS DS, the DS core for LAN Play (DS local wireless through the app's netpacket relay).

When a DS waits for another console's wireless packet it gives up after 25 ms, but it measured
those 25 ms with std::clock(): the CPU time of the whole process, every thread together. In the
app the page, the video and the sound are busy too, so the "25 ms" ran out after about 8 ms of
real time, shorter than one frame. A console that was between frames answered too late, every
exchange timed out, and races broke ("An error has occurred"). Here the wait is real time.

And as melonDS's own LAN mode does (src/net/LAN.cpp, ProcessLAN), a packet that has waited more
than a frame (16 ms) is dropped instead of handed to the game: a console that fell behind
otherwise worked through old commands, its replies carried old times the host threw away, and it
never caught up.

Usage: python3 melondsds.py /path/to/melonds-ds
"""
import sys
from pathlib import Path

root = Path(sys.argv[1])


def edit(rel, old, new):
    p = root / rel
    s = p.read_text(encoding="utf-8")
    if new in s:
        return
    if s.count(old) != 1:
        sys.exit(f"melondsds.py: {rel}: expected one match for {old[:60]!r}, found {s.count(old)}")
    p.write_text(s.replace(old, new), encoding="utf-8")


edit("src/libretro/net/mp.cpp",
     "        for(std::clock_t start = std::clock(); std::clock() < (start + (RECV_TIMEOUT_MS * CLOCKS_PER_SEC / 1000));) {",
     "        // (real time: std::clock() is the CPU time of every thread of the process)\n"
     "        for(auto start = std::chrono::steady_clock::now(); std::chrono::steady_clock::now() < start + std::chrono::milliseconds(RECV_TIMEOUT_MS);) {")
edit("src/libretro/net/mp.cpp",
     "#include <retro_assert.h>\n",
     "#include <retro_assert.h>\n#include <chrono>\n")

# (when each packet came, beside the queue of packets)
edit("src/libretro/net/mp.hpp",
     "    std::queue<Packet> receivedPackets;",
     "    std::queue<Packet> receivedPackets;\n"
     "    std::queue<std::chrono::steady_clock::time_point> receivedAt;\n"
     "    void DropStale() noexcept;")
edit("src/libretro/net/mp.hpp",
     "#include <queue>\n",
     "#include <queue>\n#include <chrono>\n")
edit("src/libretro/net/mp.cpp",
     "    receivedPackets.push(std::move(p));\n}",
     "    receivedPackets.push(std::move(p));\n"
     "    receivedAt.push(std::chrono::steady_clock::now());\n}\n\n"
     "// (melonDS's LAN.cpp: a packet that waited more than a frame is stale)\n"
     "void MpState::DropStale() noexcept {\n"
     "    auto old = std::chrono::steady_clock::now() - std::chrono::milliseconds(16);\n"
     "    while (!receivedAt.empty() && receivedAt.front() < old) {\n"
     "        receivedAt.pop();\n"
     "        receivedPackets.pop();\n"
     "    }\n"
     "}")
edit("src/libretro/net/mp.cpp",
     """std::optional<Packet> MpState::NextPacket() noexcept {
    retro_assert(IsReady());
    if(receivedPackets.empty()) {""",
     """std::optional<Packet> MpState::NextPacket() noexcept {
    retro_assert(IsReady());
    DropStale();
    if(receivedPackets.empty()) {""")
edit("src/libretro/net/mp.cpp",
     """    if(receivedPackets.empty()) {
        return std::nullopt;
    } else {
        _timeoutCount = 0;
        Packet p = receivedPackets.front();
        receivedPackets.pop();
        return p;""",
     """    if(receivedPackets.empty()) {
        return std::nullopt;
    } else {
        _timeoutCount = 0;
        Packet p = receivedPackets.front();
        receivedPackets.pop();
        receivedAt.pop();
        return p;""")
edit("src/libretro/net/mp.cpp",
     """std::optional<Packet> MpState::NextPacketBlock() noexcept {
    retro_assert(IsReady());
    if (receivedPackets.empty()) {""",
     """std::optional<Packet> MpState::NextPacketBlock() noexcept {
    retro_assert(IsReady());
    DropStale();
    if (receivedPackets.empty()) {""")
