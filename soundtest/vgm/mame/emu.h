// Sound Test stand-in for MAME's emu.h: just enough of MAME's device framework for its sound
// chip cores (src/devices/sound, BSD-3-Clause, fetched by build.sh) to build outside MAME.
// The VGM engine drives a core by calling its register functions and sound_stream_update()
// directly: no scheduler, no save states, no timers.
#pragma once
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <cstdlib>
#include <cmath>
#include <climits>
#include <algorithm>
#include <memory>
#include <vector>
#include <set>
#include <string>
#include <functional>
#include <utility>

typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef uint64_t u64;
typedef int8_t s8; typedef int16_t s16; typedef int32_t s32; typedef int64_t s64;
typedef u32 offs_t;

#define ATTR_COLD
#define NAME(x) x, #x
#define STRUCT_MEMBER(s, m) s, #m
#define FUNC(x) &x, #x
#define osd_printf_debug(...) ((void)0)
#define osd_printf_verbose(...) ((void)0)
#define osd_printf_warning(...) ((void)0)
#define osd_printf_error(...) ((void)0)
#define DECLARE_DEVICE_TYPE(Type, Class) static const int Type = 0;
#define DEFINE_DEVICE_TYPE(Type, Class, Short, Full)
#define ENDIANNESS_LITTLE 0
#define ENDIANNESS_BIG 1
#define TIMER_CALLBACK_MEMBER(name) void name(s32 param)

template <typename T> constexpr T BIT(T x, int n) noexcept { return (x >> n) & T(1); }
template <typename T> constexpr T BIT(T x, int n, int w) noexcept { return (x >> n) & ((T(1) << w) - 1); }
template <typename T, typename... B> constexpr T bitswap(T v, B... b) noexcept {
	T r = 0; int i = sizeof...(B) - 1; ((r |= T((v >> int(b)) & 1) << i--), ...); return r;
}
template <unsigned N, typename T, typename... B> constexpr T bitswap(T v, B... b) noexcept { return bitswap(v, b...); }
#define COMBINE_DATA(varptr) (*(varptr) = (*(varptr) & ~mem_mask) | (data & mem_mask))
template <typename T> std::unique_ptr<T> make_unique_clear(size_t n) { return std::unique_ptr<T>(new std::remove_extent_t<T>[n]()); }
template <typename T> std::unique_ptr<T> make_unique_clear() { return std::unique_ptr<T>(new T()); }
namespace util {
template <typename T> constexpr T sext(T v, int bits) noexcept {
	using S = std::make_signed_t<T>; return T(S(v << (sizeof(T) * 8 - bits)) >> (sizeof(T) * 8 - bits));
}
}

struct attotime {
	double s = 0;
	static attotime from_hz(double hz) { return {hz > 0 ? 1.0 / hz : 0}; }
	static attotime from_ticks(u64 t, u32 hz) { return {hz ? double(t) / hz : 0}; }
	static attotime from_usec(u64 u) { return {u / 1e6}; }
	static attotime from_nsec(u64 n) { return {n / 1e9}; }
	static const attotime zero, never;
	double as_double() const { return s; }
	attotime operator*(u32 k) const { return {s * k}; }
	attotime operator+(const attotime& o) const { return {s + o.s}; }
	attotime operator/(double k) const { return {s / k}; }
};
inline const attotime attotime::zero{0}, attotime::never{1e30};

struct emu_timer {
	void adjust(attotime, s32 = 0, attotime = attotime::never) {}
	void enable(bool = true) {}
	bool enabled() const { return false; }
	void reset(attotime = attotime::never) {}
};
// a deferred call (MAME syncs it to the scheduler): Sound Test runs it at once
struct timer_expired_delegate {
	std::function<void(s32)> fn;
	timer_expired_delegate() {}
	template <typename C, typename O> timer_expired_delegate(void (C::*m)(s32), const char*, O* o) : fn([o, m](s32 p) { (o->*m)(p); }) {}
	void operator()(s32 p) const { if (fn) fn(p); }
};
struct device_scheduler {
	void synchronize(timer_expired_delegate d = {}, s32 param = 0) { d(param); }
};
#define ALLOW_SAVE_TYPE(...)
struct running_machine {
	device_scheduler sched;
	attotime now;               // set by the VGM engine before each update (cores that run to "now")
	bool side_effects_disabled() const { return false; }
	attotime time() const { return now; }
	std::string describe_context() const { return ""; }
	device_scheduler& scheduler() { return sched; }
	u32 rand() { return (u32)std::rand(); }
};
struct machine_config {};
typedef int device_type;
template <typename Sig> struct device_delegate;
template <typename R, typename... A> struct device_delegate<R (A...)> {
	template <typename... B> device_delegate(B&&...) {}
	template <typename... B> void set(B&&...) {}
	void resolve() {}
	bool isnull() const { return true; }
	R operator()(A...) const { return R(); }
};
struct tiny_rom_entry {};
typedef u32 feature_type;
namespace feature { enum : u32 { NONE = 0, SOUND = 1 }; }

class device_t {
public:
	device_t(const machine_config&, int, const char*, device_t*, u32 clock) : m_clock(clock) {}
	virtual ~device_t() {}
	u32 clock() const { return m_clock; }
	void set_clock(u32 c) { m_clock = c; device_clock_changed(); }
	void set_unscaled_clock(u32 c) { set_clock(c); }
	running_machine& machine() { return m_machine; }
	const running_machine& machine() const { return m_machine; }
	bool started() const { return true; }
	const char* tag() const { return "st"; }
	template <typename... A> void save_item(A&&...) {}
	template <typename... A> void save_pointer(A&&...) {}
	template <typename... A> emu_timer* timer_alloc(A&&...) { m_timers.emplace_back(new emu_timer); return m_timers.back().get(); }
	template <typename... A> void logerror(A&&...) {}
	attotime clocks_to_attotime(u64 c) const { return attotime::from_ticks(c, m_clock); }
	u64 attotime_to_clocks(const attotime& t) const noexcept { return u64(t.s * m_clock); }
	virtual void device_start() {}
	virtual void device_reset() {}
	virtual void device_stop() {}
	virtual void device_clock_changed() {}
	virtual void device_post_load() {}
	u32 m_clock;
	running_machine m_machine;
	std::vector<std::unique_ptr<emu_timer>> m_timers;
};

// one call of sound_stream_update() fills n samples on every output
class sound_stream {
public:
	typedef float sample_t;
	sound_stream(int outs, u32 rate) : nout(outs), rate(rate) {}
	int nout; u32 rate; int n = 0;
	std::vector<sample_t> out;
	void begin(int samples) { n = samples; out.assign((size_t)nout * n, 0.f); }
	void update() {}
	int samples() const { return n; }
	u32 sample_rate() const { return rate; }
	void set_sample_rate(u32 r) { rate = r; }
	int output_count() const { return nout; }
	int input_count() const { return 0; }
	sample_t get(int, int) const { return 0; }
	void put(int ch, int i, sample_t v) { out[(size_t)ch * n + i] = v; }
	void add(int ch, int i, sample_t v) { out[(size_t)ch * n + i] += v; }
	void put_int(int ch, int i, s32 v, s32 scale) { put(ch, i, sample_t(v) / scale); }
	void add_int(int ch, int i, s32 v, s32 scale) { add(ch, i, sample_t(v) / scale); }
	void put_int_clamp(int ch, int i, s32 v, s32 scale) { put_int(ch, i, std::clamp(v, -scale, scale - 1), scale); }
	void fill(int ch, sample_t v) { for (int i = 0; i < n; i++) put(ch, i, v); }
	void fill(int ch, sample_t v, int start) { for (int i = start; i < n; i++) put(ch, i, v); }
};

class device_sound_interface {
public:
	device_sound_interface(const machine_config&, device_t&) {}
	virtual ~device_sound_interface() {}
	sound_stream* stream_alloc(int, int outs, u32 rate) { m_st.reset(new sound_stream(outs, rate)); return m_st.get(); }
	virtual void sound_stream_update(sound_stream& stream) = 0;
	std::unique_ptr<sound_stream> m_st;
};

// ROM: Sound Test fills it from the VGM's data blocks
template <int AddrWidth, int DataWidth = 0, int AddrShift = 0, int Endian = ENDIANNESS_LITTLE>
class device_rom_interface {
public:
	device_rom_interface(const machine_config&, device_t&) {}
	virtual ~device_rom_interface() {}
	std::vector<u8> st_rom;
	static constexpr u32 st_mask = AddrWidth >= 32 ? 0xFFFFFFFFu : ((1u << AddrWidth) - 1);
	u32 st_base = 0;                 // ROM bank offset (uPD7759's bank register)
	bool st_sega = false; u32 st_bank[2] = {0, 0};   // Sega Model 1 / Multi 32 banking of a MultiPCM's ROM
	u8 read_byte(offs_t a) {
		if (st_sega) { a &= 0x1FFFFF; if (a & 0x100000) a = (a & 0x7FFFF) | st_bank[(a >> 19) & 1]; }
		else a = (a & st_mask) + st_base;
		return a < st_rom.size() ? st_rom[a] : 0;
	}
	u16 read_word(offs_t a) {
		return Endian == ENDIANNESS_BIG ? (read_byte(a) << 8 | read_byte(a + 1)) : (read_byte(a) | read_byte(a + 1) << 8);
	}
	void st_put(u32 total, u32 start, const u8* d, u32 n) {
		if (st_rom.size() < total) st_rom.resize(total, 0);
		if (start + n > st_rom.size()) st_rom.resize(start + n, 0);
		memcpy(st_rom.data() + start, d, n);
	}
	virtual void rom_bank_pre_change() {}
	// external RAM written through the chip (YMF271's SRAM port)
	struct st_space {
		device_rom_interface* d;
		void write_byte(offs_t a, u8 v) { a &= st_mask; if (a >= d->st_rom.size()) d->st_rom.resize(a + 1, 0); d->st_rom[a] = v; }
		u8 read_byte(offs_t a) { return d->read_byte(a); }
	};
	st_space space(int = 0) { return {this}; }
};

template <typename... A> struct st_devcb {
	template <typename... B> st_devcb(B&&...) {}
	template <typename... B> void operator()(B&&...) {}
	template <typename... B> st_devcb& bind(B&&...) { return *this; }
	void resolve_safe(...) {}
	void resolve() {}
	bool isunset() const { return true; }
	bool isnull() const { return true; }
};
using devcb_write_line = st_devcb<>;
using devcb_write8 = st_devcb<>;
using devcb_write16 = st_devcb<>;
using devcb_write32 = st_devcb<>;
struct devcb_read8 : st_devcb<> { using st_devcb<>::st_devcb; u8 operator()(...) { return 0; } };
struct devcb_read16 : st_devcb<> { using st_devcb<>::st_devcb; u16 operator()(...) { return 0; } };

// the cores keep their state private; the VGM engine reads voice outputs directly
#define private public
#define protected public
