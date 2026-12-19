// Sound Test stand-in for blip_buf.h (used by Furnace's VSU core): Sound Test reads each
// channel's output (VSU::last_output) instead of mixing through a band-limited buffer.
#pragma once
typedef struct blip_t blip_buffer_t;
static inline void blip_add_delta(blip_buffer_t*, unsigned int, int) {}
