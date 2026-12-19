#pragma once
// Sound Test stand-in for MAME's logmacro.h: logging compiled out
#ifndef LOG_GENERAL
#define LOG_GENERAL (1U << 0)
#endif
#define LOGMASKED(...) ((void)0)
#define LOG(...) ((void)0)
