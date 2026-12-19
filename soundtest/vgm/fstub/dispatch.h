// Sound Test stand-in for Furnace's engine/dispatch.h. Furnace's SAA1099 and VSU cores include
// it only for the per-channel oscilloscope buffer; Sound Test reads channel outputs itself, so
// this keeps the cores building outside Furnace (build.sh puts fstub/a/b on the include path,
// so "../../dispatch.h" lands here).
#pragma once
#include <stddef.h>
struct DivDispatchOscBuffer {
  unsigned int needle = 0;
  short data[16];
  short last = 0;
  void putSample(size_t, short v) { last = v; }
};
