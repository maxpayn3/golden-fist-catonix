#!/usr/bin/env python3
"""(CATONIX) The one change this app makes to Mesa's Turnip before building it: what a window's images are.

usage: tools/android/turnip_patch.py MESA_SOURCE

Android gives the driver a window's images as memory the phone's allocator laid out, and Turnip has to write them the
way the screen will read them. From an app it can ask nobody, so it looks into the allocator's handle for Qualcomm's
mark ("gmsm") and, behind it, a flag that says compressed (UBWC) or not. A newer allocator's handle has no mark there:
Turnip then takes the layout for unknown and chooses its own, compressed one, while the allocator, which compresses
only for who asks (Turnip never does), made plain rows. The screen shows compressed data as rows of dots: a Motorola
Edge 60 Stylus (Adreno 710, Android 16) with Mesa 26.3.3. So: the mark is looked for in the whole handle, and without
one the image is plain. What was found is told once on stderr, the game's log.
TTT2_WINDOW_IMAGES=plain, compressed or mesa (as Mesa has it) overrides it, for tests.

Mesa is MIT-licensed; this change too.
"""
import sys
from pathlib import Path

OLD = """#ifdef HAS_FREEDRENO
   uint32_t gmsm = ('g' << 24) | ('m' << 16) | ('s' << 8) | 'm';
   if (hnd->handle->numInts >= 2 && hnd->handle->data[hnd->handle->numFds] == gmsm) {
      /* This UBWC flag was introduced in a5xx. */
      bool ubwc = hnd->handle->data[hnd->handle->numFds + 1] & 0x08000000;
      out->modifier = ubwc ? DRM_FORMAT_MOD_QCOM_COMPRESSED : DRM_FORMAT_MOD_LINEAR;
   }
#endif
"""
NEW = """#ifdef HAS_FREEDRENO
   out->modifier = ttt2_window_modifier(hnd->handle->numFds, hnd->handle->numInts, hnd->handle->data,
                                        hnd->pixel_stride);
#endif
"""
FUNCTION = """#ifdef HAS_FREEDRENO
/* TTT2 (tools/android/turnip_patch.py): the layout of a buffer of Qualcomm's allocator, by its handle. */
#include <stdio.h>
#include <stdlib.h>
static uint64_t
ttt2_window_modifier(int fds, int ints, const int *data, int stride)
{
   const uint32_t gmsm = ('g' << 24) | ('m' << 16) | ('s' << 8) | 'm';
   const char *asked = getenv("TTT2_WINDOW_IMAGES");
   int mark = -1;
   for (int i = 0; i + 1 < ints && mark < 0; i++) {
      if ((uint32_t)data[fds + i] == gmsm)
         mark = i;
   }
   uint64_t modifier = DRM_FORMAT_MOD_LINEAR;
   /* This UBWC flag was introduced in a5xx. */
   if (mark >= 0 && ((uint32_t)data[fds + mark + 1] & 0x08000000u))
      modifier = DRM_FORMAT_MOD_QCOM_COMPRESSED;
   if (asked && !strcmp(asked, "plain"))
      modifier = DRM_FORMAT_MOD_LINEAR;
   else if (asked && !strcmp(asked, "compressed"))
      modifier = DRM_FORMAT_MOD_QCOM_COMPRESSED;
   else if (asked && !strcmp(asked, "mesa") && mark != 0)
      modifier = DRM_FORMAT_MOD_INVALID;
   static int told;
   if (!told) {
      told = 1;
      fprintf(stderr, "ttt2: Turnip: the window's images are %s (the allocator's handle: %d files, %d numbers, %s%d; "
                      "%d pixels a row)\\n",
              modifier == DRM_FORMAT_MOD_LINEAR ? "plain" : modifier == DRM_FORMAT_MOD_INVALID ? "Mesa's choice" : "compressed",
              fds, ints, mark < 0 ? "no mark " : "its mark at ", mark, stride);
   }
   return modifier;
}
#endif

static int
fallback_gralloc_get_buffer_info("""


def main():
    path = Path(sys.argv[1]) / "src/util/u_gralloc/u_gralloc_fallback.c"
    text = path.read_text()
    if "ttt2_window_modifier" in text:
        return
    start = "static int\nfallback_gralloc_get_buffer_info("
    if text.count(OLD) != 1 or text.count(start) != 1:
        sys.exit(f"{path}: not the text turnip_patch.py knows: look at it again for this Mesa")
    path.write_text(text.replace(OLD, NEW).replace(start, FUNCTION))
    print(f"{path}: patched", file=sys.stderr)


main()
