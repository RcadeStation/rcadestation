// Forced into every Sound Test source (build.sh -include): the chip cores' debug printf()s
// would pull the C library's file output into st.wasm, and with it imports the page would
// have to provide. Sound Test never shows that output, so the calls compile to nothing.
#pragma once
#include <stdio.h>
#define printf(...) ((void)0)
