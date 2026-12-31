#!/bin/bash
# (CATONIX) Python for the app: what the added fighters' own importer (tools/characters, Python with numpy and Pillow)
# needs to make a fighter ON the phone, as static libraries that launcher/fighters links with it into one program
# (libttt2-packmaker.so: no Python to install, nothing downloaded on the phone, nothing loaded at run time). From pinned
# sources, each checked by its SHA-256:
#   CPython  its interpreter and the standard modules the importer uses, all built in (no sockets, no dlopen)
#   numpy    _multiarray_umath, _umath_linalg, _pocketfft_umath, built in
#   Pillow   _imaging with zlib, built in (no JPEG, no fonts)
# numpy is built for the ABI's plain instructions only (no run-time choice of faster ones by processor, no BLAS), and
# the C library's maths is linked in from the NDK (never the phone's own): the same input gives the same bytes on every
# phone, which two phones in one online match compare.
#
# usage: tools/android/python.sh ABI DEPS OUT
#   ABI   arm64-v8a, x86_64 (the emulator), or linux-arm64 (a test on a PC: Debian's aarch64-linux-gnu gcc, run by
#         qemu-aarch64-static)
#   DEPS  folder for the downloads, the sources and the build folders (outside the repository)
#   OUT   where the result goes: OUT/include (Python's and numpy's headers), OUT/lib/libpython3.13.a,
#         OUT/lib/*.o (the packages' modules, one object each), OUT/python.zip (the standard library, numpy and Pillow
#         as .pyc), OUT/NOTICE
# Needs: Python 3.13 (any 3.13: it builds CPython's own frozen modules and the .pyc) with pip, ninja, make, zlib's
# headers in the toolchain. Environment: ANDROID_NDK_HOME, JOBS; PYTHON (default python3.13).
set -euo pipefail
if [ $# -ne 3 ]; then
    sed -n '2,/^set -euo/p' "$0" | sed '$d; s/^# \{0,1\}//'
    exit 2
fi
abi=$1
deps=$(mkdir -p "$2" && cd "$2" && pwd)
out=$(mkdir -p "$3" && cd "$3" && pwd)
jobs=${JOBS:-$(nproc)}
python=$(command -v "${PYTHON:-python3.13}") || { echo "error: Python 3.13 is needed (PYTHON)" >&2; exit 1; }
[ "$("$python" -c 'import sys; print("%d.%d" % sys.version_info[:2])')" = 3.13 ] ||
    { echo "error: $python is not Python 3.13" >&2; exit 1; }
api=33
case $abi in
    arm64-v8a|x86_64)
        ndk=${ANDROID_NDK_HOME:?set ANDROID_NDK_HOME}
        bin=$ndk/toolchains/llvm/prebuilt/linux-x86_64/bin
        machine=aarch64 && [ "$abi" = x86_64 ] && machine=x86_64
        host=$machine-linux-android
        cc=$bin/$host$api-clang cxx=$bin/$host$api-clang++
        ar=$bin/llvm-ar readelf=$bin/llvm-readelf objcopy=$bin/llvm-objcopy ld=$bin/ld.lld strip=$bin/llvm-strip
        zlib_cflags= zlib_libs=-lz
        # (16 KB pages: what the phones of Android 15 and later may have)
        flags="-O2 -fPIC -ffunction-sections -fdata-sections -fvisibility=hidden -ffp-contract=off"
        system=android cxx_more=
        ;;
    linux-arm64)
        machine=aarch64 host=aarch64-linux-gnu
        cc=$host-gcc cxx=$host-g++ ar=$host-ar readelf=$host-readelf objcopy=$host-objcopy ld=$host-ld strip=$host-strip
        zlib_cflags="-I$deps/linux-arm64/zlib/include" zlib_libs="$deps/linux-arm64/zlib/lib/libz.a"
        flags="-O2 -fPIC -ffunction-sections -fdata-sections -fvisibility=hidden -ffp-contract=off"
        system=linux cxx_more=", '-fno-gnu-unique'"
        ;;
    *) echo "unknown ABI '$abi'" >&2; exit 1 ;;
esac
work=$deps/$abi
mkdir -p "$deps/download" "$deps/source" "$work"

# name, version, URL, SHA-256
sources=(
    "cpython 3.13.18 https://github.com/python/cpython/archive/refs/tags/v3.13.18.tar.gz ad6d6db52211bb22b7d1ae854ad16f958efad55f588ff81e34df41b3712b3188"
    "numpy 2.5.5 https://files.pythonhosted.org/packages/4e/3a/8770c288c47f0b5c2a786d3c20e79f66fd245f2d42cd232d7cd5e00e83e5/numpy-2.5.5.tar.gz 5cddc243c75114ba845f01b1f87aca1572dbf7b6c2d88636ed3e1d2bccd7f1bf"
    "pillow 13.0.0 https://files.pythonhosted.org/packages/ce/a4/9cc30690a394a8305e8be4c9036aa16d0dfddadd09079860b582f562496d/pillow-13.0.0.tar.gz cdcd1ba258178f7356d74170c9a81ba4eab6a5d55748bc402a5a2a6fe6be3510"
    "zlib 1.3.1 https://github.com/madler/zlib/releases/download/v1.3.1/zlib-1.3.1.tar.gz 9a93b2b7dfdac77ceba5a558a580e74667dd6fede4585b91eefb60f03b72df23"
)
# (Cython, which writes numpy's C, is a build tool only: its pure Python wheel, checked the same way below.)
fetch() {
    local entry name version url sha folder archive
    for entry in "${sources[@]}"; do
        read -r name version url sha <<<"$entry"
        [ "$name" = "$1" ] || continue
        folder=$deps/source/$name-$version archive=$deps/download/$name-$version.tar.gz
        if [ ! -f "$folder/.unpacked" ]; then
            if ! echo "$sha  $archive" | sha256sum -c --status 2>/dev/null; then
                curl -fsSL --retry 3 -o "$archive.part" "$url"
                echo "$sha  $archive.part" | sha256sum -c --status ||
                    { echo "error: $name $version ($url) is not the pinned file" >&2; exit 1; }
                mv "$archive.part" "$archive"
            fi
            rm -rf "$folder" && mkdir -p "$folder"
            tar -xf "$archive" -C "$folder" --strip-components=1
            touch "$folder/.unpacked"
        fi
        fetched=$folder
        return 0
    done
    echo "error: no source '$1'" >&2
    exit 1
}

if [ "$abi" = linux-arm64 ] && [ ! -f "$work/zlib/lib/libz.a" ]; then
    fetch zlib
    rm -rf "$work/zlib-build" && cp -a "$fetched" "$work/zlib-build"
    (cd "$work/zlib-build" && CC=$cc AR=$ar ./configure --static --prefix="$work/zlib" >/dev/null &&
        make -j "$jobs" install >/dev/null 2>&1)
fi

# ---------------------------------------------------------------- CPython
fetch cpython
cpython=$fetched
prefix=$work/prefix
if [ ! -f "$prefix/.done" ]; then
    echo "== CPython for $abi" >&2
    rm -rf "$work/cpython" "$prefix" && mkdir -p "$work/cpython"
    # Not in the program: what needs other libraries, processes or the network, and the tests.
    {
        echo "ac_cv_file__dev_ptmx=no"
        echo "ac_cv_file__dev_ptc=no"
        echo "ac_cv_func_dlopen=no"
        for module in _asyncio _lsprof _interpreters _interpchannels _interpqueues _zoneinfo _decimal _lzma _bz2 \
            pyexpat _elementtree _codecs_cn _codecs_hk _codecs_iso2022 _codecs_jp _codecs_kr _codecs_tw \
            _multibytecodec _socket syslog termios _posixshmem _multiprocessing _ctypes _uuid _sqlite3 _ssl _hashlib \
            _curses _curses_panel _tkinter _gdbm _dbm readline grp; do
            echo "py_cv_module_$module=n/a"
        done
    } > "$work/cpython/config.site"
    # (On Android its programs are linked with the system's log library, which has no static form: a stand-in, never
    # called, as the program has a stdout.)
    log=
    if [ "$system" = android ]; then
        mkdir -p "$work/log"
        echo 'int __android_log_write(int p, const char* t, const char* s) { return p && t && s ? 1 : 0; }' > "$work/log/log.c"
        "$cc" $flags -c "$work/log/log.c" -o "$work/log/log.o"
        "$ar" rcs "$work/log/liblog.a" "$work/log/log.o"
        log=" -L$work/log"
    fi
    (
        cd "$work/cpython"
        export CONFIG_SITE=$PWD/config.site MODULE_BUILDTYPE=static CC=$cc CXX=$cxx AR=$ar READELF=$readelf \
            CFLAGS="$flags" LDFLAGS="-static$log" LINKFORSHARED=" " ZLIB_CFLAGS=$zlib_cflags ZLIB_LIBS=$zlib_libs
        "$cpython/configure" --host="$host" --build="$(uname -m)-pc-linux-gnu" --with-build-python="$python" \
            --prefix="$prefix" --disable-shared --without-ensurepip --disable-test-modules --without-readline \
            --disable-ipv6 --without-doc-strings > configure.log 2>&1 ||
            { tail -20 configure.log >&2; grep -m8 -A3 'error:' config.log >&2; exit 1; }
        if [ "$system" = android ]; then
            # (The NDK's static C library also has the functions of later Androids than the app's lowest, which its
            # headers do not declare: those are not there for Python either.)
            printf '#define _GNU_SOURCE 1\n#include <%s.h>\n' dirent errno fcntl grp locale math poll pthread pty pwd \
                sched semaphore signal spawn stdio stdlib string time unistd utime wchar sys/auxv sys/epoll sys/eventfd \
                sys/file sys/ioctl sys/mman sys/mount sys/prctl sys/random sys/resource sys/select sys/sendfile \
                sys/socket sys/stat sys/statvfs sys/syscall sys/sysmacros sys/time sys/timerfd sys/times sys/types \
                sys/uio sys/utsname sys/wait sys/xattr net/if netdb arpa/inet netinet/in > declared.h
            export cc
            sed -n 's/^ac_cv_func_\([a-z0-9_]*\)=yes$/\1/p' config.log | sort -u | xargs -P "$jobs" -I{} sh -c \
                'echo "#include \"declared.h\"
void* p = (void*)&{};" > declared-{}.c; "$cc" -w -c declared-{}.c -o declared-{}.o 2> declared-{}.log || echo {}' \
                > undeclared
            rm -f declared-*
            echo "not declared for Android $api: $(tr '\n' ' ' < undeclared)" >&2
            while read -r f; do
                sed -i "s/^#define HAVE_$(echo "$f" | tr '[:lower:]' '[:upper:]') 1\$/\/* & (not declared) *\//" pyconfig.h
            done < undeclared
        fi
        make -j "$jobs" > make.log 2>&1 || { grep -m5 -B2 -A8 'error:' make.log >&2; tail -5 make.log >&2; exit 1; }
        make install > install.log 2>&1 || { tail -20 install.log >&2; exit 1; }
    )
    touch "$prefix/.done"
fi

# ---------------------------------------------------------------- numpy (Meson, its own copy; Cython for the build)
fetch numpy
numpy=$fetched
tools=$deps/tools
if [ ! -f "$tools/.done" ]; then
    rm -rf "$tools"
    echo "cython==3.2.9 --hash=sha256:a2b0e87f6b80790c929308ca0831d686f7a180feab684fe8cd4a4380bd96aaca" > "$deps/tools.txt"
    "$python" -m pip install --quiet --disable-pip-version-check --no-deps --only-binary :all: --platform any \
        --require-hashes --target "$tools" -r "$deps/tools.txt"
    touch "$tools/.done"
fi
modules=(numpy/_core/_multiarray_umath numpy/linalg/_umath_linalg numpy/fft/_pocketfft_umath)
sysconfigdata=$(basename "$(ls "$prefix"/lib/python3.13/_sysconfigdata_*.py)" .py)
if [ ! -f "$work/numpy/.done" ]; then
    echo "== numpy for $abi" >&2
    rm -rf "$work/numpy" "$work/sysconfig" && mkdir -p "$work/sysconfig"
    cp "$prefix/lib/python3.13/$sysconfigdata.py" "$work/sysconfig/"
    # (Meson looks for it by its name on the PC too, not only as the cross file names it.)
    mkdir -p "$work/bin"
    printf '#!/bin/sh\nunset _PYTHON_SYSCONFIGDATA_NAME _PYTHON_HOST_PLATFORM\nPYTHONPATH="%s" exec "%s" -m cython "$@"\n' \
        "$tools" "$python" > "$work/bin/cython"
    chmod +x "$work/bin/cython"
    quoted=$(printf "'%s', " $flags)
    cat > "$work/numpy.cross" <<END
[binaries]
c = '$cc'
cpp = '$cxx'
ar = '$ar'
strip = '$strip'
cython = '$work/bin/cython'
[built-in options]
c_args = [${quoted%, }]
cpp_args = [${quoted%, }$cxx_more]
[host_machine]
system = '$system'
cpu_family = '$machine'
cpu = '$machine'
endian = 'little'
[properties]
needs_exe_wrapper = true
longdouble_format = 'IEEE_QUAD_LE'
END
    export PYTHONPATH=$work/sysconfig _PYTHON_SYSCONFIGDATA_NAME=$sysconfigdata _PYTHON_HOST_PLATFORM=linux-$machine
    PATH=$work/bin:$PATH "$python" "$numpy/vendored-meson/meson/meson.py" setup "$work/numpy" "$numpy" --cross-file "$work/numpy.cross" \
        -Dblas=none -Dlapack=none -Dcpu-baseline=none -Dcpu-dispatch=none -Dbuildtype=release \
        > "$work/numpy.log" 2>&1 || { tail -30 "$work/numpy.log" >&2; exit 1; }
    targets=$(ninja -C "$work/numpy" -t targets all | sed -n 's/^\(numpy[^ ]*\.so\): .*_LINKER.*/\1/p')
    wanted=()
    for m in "${modules[@]}"; do wanted+=("$(grep "^$m\." <<<"$targets")"); done
    PATH=$work/bin:$PATH ninja -C "$work/numpy" -j "$jobs" "${wanted[@]}" >> "$work/numpy.log" 2>&1 ||
        { grep -m5 -A8 'error:' "$work/numpy.log" >&2; tail -5 "$work/numpy.log" >&2; exit 1; }
    unset PYTHONPATH _PYTHON_SYSCONFIGDATA_NAME _PYTHON_HOST_PLATFORM
    printf '%s\n' "${wanted[@]}" > "$work/numpy/.done"
fi

mkdir -p "$out/lib" "$out/include"
# One module's objects and the libraries it was linked with -> one object that shows only its PyInit function (each
# module has its own copy of numpy's helpers under the same names). The C++ templates' section groups end here
# (--force-group-allocation): a group kept from another module would have this one's symbols hidden in it.
one_object() { # MODULE'S LAST NAME, TARGET, OBJECTS AND ARCHIVES...
    local name=$1 target=$2
    shift 2
    "$ld" -r --force-group-allocation -o "$target.tmp" --start-group "$@" --end-group
    "$objcopy" --keep-global-symbol="PyInit_$name" "$target.tmp" "$target"
    rm -f "$target.tmp"
}
mapfile -t wanted < "$work/numpy/.done"
for i in "${!modules[@]}"; do
    name=${modules[$i]##*/}
    mapfile -t parts < <(cd "$work/numpy" && ninja -t commands "${wanted[$i]}" | tail -1 | tr ' ' '\n' |
        grep -E '\.(o|a)$' | grep -v '/libpython3' | awk '!seen[$0]++')
    [ ${#parts[@]} -gt 0 ] || { echo "error: no objects of $name" >&2; exit 1; }
    (cd "$work/numpy" && one_object "$name" "$out/lib/$name.o" "${parts[@]}")
done

# ---------------------------------------------------------------- Pillow's _imaging
fetch pillow
pillow=$fetched
if [ ! -f "$work/pillow/.done" ]; then
    echo "== Pillow for $abi" >&2
    rm -rf "$work/pillow" && mkdir -p "$work/pillow"
    version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$pillow/src/PIL/_version.py")
    # (its setup.py's own lists of files)
    "$python" - "$pillow/setup.py" > "$work/pillow/files" <<'END'
import ast, sys
lists = {}
for node in ast.parse(open(sys.argv[1]).read()).body:
    if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("_IMAGING", "_LIB_IMAGING"):
        lists[node.targets[0].id] = ast.literal_eval(node.value)
print("src/_imaging.c")
print("src/libImaging/Mode.c")
for n in lists["_IMAGING"]:
    print("src/%s.c" % n)
for n in lists["_LIB_IMAGING"]:
    print("src/libImaging/%s.c" % n)
END
    export cc flags pillow work prefix zlib_cflags version
    xargs -P "$jobs" -I{} bash -c '
        o=$work/pillow/$(echo "{}" | tr / _).o
        $cc $flags $zlib_cflags -std=c11 -D_GNU_SOURCE -DHAVE_LIBZ -DPILLOW_VERSION="\"$version\"" \
            -I"$prefix/include/python3.13" -I"$pillow/src/libImaging" -c "$pillow/{}" -o "$o"' < "$work/pillow/files"
    touch "$work/pillow/.done"
fi
one_object _imaging "$out/lib/_imaging.o" "$work"/pillow/*.o

# ---------------------------------------------------------------- the results
cp "$prefix/lib/libpython3.13.a" "$out/lib/"
"$ar" qs "$out/lib/libpython3.13.a" "$work"/cpython/Modules/_hacl/*.o # (hashlib's SHA-2: a library of its own there)
[ "$system" != android ] || "$ar" qs "$out/lib/libpython3.13.a" "$work/log/log.o"
"$strip" --strip-debug "$out"/lib/*.o "$out/lib/libpython3.13.a"
rm -rf "$out/include" && cp -a "$prefix/include/python3.13" "$out/include"
"$python" "$(dirname "$0")/python_zip.py" "$out/python.zip" "$prefix/lib/python3.13" "$numpy" "$work/numpy" "$pillow"
{
    echo "CPython 3.13.18 (Python Software Foundation License):"; cat "$cpython/LICENSE"
    echo; echo "numpy 2.5.5 (BSD-3-Clause and what it bundles):"; cat "$numpy/LICENSE.txt"
    find "$numpy/numpy" -name 'LICENSE*' | sort | while read -r f; do
        echo; echo "-- ${f#"$numpy"/}"; cat "$f"
    done
    echo; echo "Pillow 13.0.0 (MIT-CMU):"; cat "$pillow/LICENSE"
} > "$out/NOTICE"
ls -l "$out/lib" "$out/python.zip" >&2
