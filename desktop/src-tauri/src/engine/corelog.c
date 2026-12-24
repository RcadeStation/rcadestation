/* Cores log through a printf-style callback (retro_log_printf_t), which stable Rust can't
 * define: this formats each message and hands the line to the engine (engine/mod.rs). */
#include <stdarg.h>
#include <stdio.h>

extern void rcade_core_log_line(unsigned level, const char *msg);

void rcade_core_log(unsigned level, const char *fmt, ...) {
    char buf[2048];
    va_list ap;
    if (!fmt) return;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    rcade_core_log_line(level, buf);
}
