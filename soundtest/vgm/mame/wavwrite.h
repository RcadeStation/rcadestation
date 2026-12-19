#pragma once
// Sound Test stand-in: the cores' debug WAV dumps are never used
#include <memory>
namespace util {
struct wav_file {};
using wav_file_ptr = std::unique_ptr<wav_file>;
inline wav_file_ptr wav_open(...) { return nullptr; }
inline void wav_add_data_16(...) {}
}
