#pragma once

// (CATONIX) What the title has to say with a crash's report (stderr), once: set by title/roster.cpp, called by
// diagnostics.cpp. (Here and not in cafe/runtime.h, which is part of the kit.)
namespace cafe {
extern void (*g_fault_notes)();
} // namespace cafe
