// ttt2-packmaker (CATONIX): makes a fighter's pack ON the phone from the player's own disc image (Gon, from Tekken 3).
// The importer that makes the packs on a PC (tools/characters, Python with numpy and Pillow) runs here as it is: this
// program holds Python, those packages and the importer's modules (tools/android/python.sh builds them in; the .pyc
// files are a zip at this program's own end). What the added fighters share is then made again by the C++ importer, as
// after an import from a file.
//
//   ttt2-packmaker check --disc NAME PATH [--disc NAME PATH]...
//       one line of JSON: whether the files (a .cue and its .bin files, one .bin, or an .iso) are the disc image the
//       importer reads, or why not (tools/android/ttt2_phone.py)
//   ttt2-packmaker add FIGHTER... [--disc NAME PATH]... --game GAME --out FOLDER
//       the launcher's progress lines, as `ttt2-fighters import`; GAME: the player's .wua or an installed folder.
//       CATONIX the cat needs no disc image
//
// The Android app runs it as lib/ABI/libttt2-packmaker.so (FightersService; the check: the launcher itself), with the
// files the player chose as open files it inherits (/proc/self/fd/N).
//
// The same disc image and game make the same files on every phone (two phones compare them before an online match):
// Python's hashing is fixed (its seed would order sets anew in each run), and the maths is this program's own (linked
// in, no choice by processor).

#define PY_SSIZE_T_CLEAN
#include <Python.h>

#include "archive.h"
#include "fighters.h"
#include "i18n.h"

#include <atomic>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <string>
#include <unistd.h>
#include <vector>

extern "C" {
PyObject* PyInit__multiarray_umath(void);
PyObject* PyInit__umath_linalg(void);
PyObject* PyInit__pocketfft_umath(void);
PyObject* PyInit__imaging(void);
}

namespace {

// ------------------------------------------------------------------------------------------------ _ttt2game
// The player's .wua for the importer: Wua(path), .names(folder) -> [name], .read(path[, offset, size]) -> bytes or None.

struct WuaObject {
    PyObject_HEAD
    fighters::game::Wua* wua;
};

int wua_init(PyObject* self, PyObject* args, PyObject*) {
    const char* path = nullptr;
    if (!PyArg_ParseTuple(args, "s", &path)) return -1;
    try {
        reinterpret_cast<WuaObject*>(self)->wua = new fighters::game::Wua(path);
    } catch (const std::exception& e) {
        PyErr_SetString(PyExc_RuntimeError, e.what());
        return -1;
    }
    return 0;
}

void wua_dealloc(PyObject* self) {
    PyTypeObject* type = Py_TYPE(self);
    delete reinterpret_cast<WuaObject*>(self)->wua;
    type->tp_free(self);
    Py_DECREF(type);
}

PyObject* wua_names(PyObject* self, PyObject* args) {
    const char* folder = nullptr;
    if (!PyArg_ParseTuple(args, "s", &folder)) return nullptr;
    try {
        const std::vector<std::string> names = reinterpret_cast<WuaObject*>(self)->wua->names(folder);
        PyObject* out = PyList_New(0);
        if (!out) return nullptr;
        for (const std::string& n : names) {
            PyObject* s = PyUnicode_DecodeLatin1(n.data(), static_cast<Py_ssize_t>(n.size()), nullptr);
            if (!s || PyList_Append(out, s) != 0) {
                Py_XDECREF(s);
                Py_DECREF(out);
                return nullptr;
            }
            Py_DECREF(s);
        }
        return out;
    } catch (const std::exception& e) {
        PyErr_SetString(PyExc_RuntimeError, e.what());
        return nullptr;
    }
}

PyObject* wua_read(PyObject* self, PyObject* args) {
    const char* path = nullptr;
    unsigned long long offset = 0, size = ~0ull;
    if (!PyArg_ParseTuple(args, "s|KK", &path, &offset, &size)) return nullptr;
    try {
        const std::optional<std::string> data = reinterpret_cast<WuaObject*>(self)->wua->read(path, offset, size);
        if (!data) Py_RETURN_NONE;
        return PyBytes_FromStringAndSize(data->data(), static_cast<Py_ssize_t>(data->size()));
    } catch (const std::exception& e) {
        PyErr_SetString(PyExc_RuntimeError, e.what());
        return nullptr;
    }
}

PyMethodDef wua_methods[] = {{"names", wua_names, METH_VARARGS, nullptr},
                             {"read", wua_read, METH_VARARGS, nullptr},
                             {nullptr, nullptr, 0, nullptr}};
PyType_Slot wua_slots[] = {{Py_tp_init, reinterpret_cast<void*>(wua_init)},
                           {Py_tp_new, reinterpret_cast<void*>(PyType_GenericNew)},
                           {Py_tp_dealloc, reinterpret_cast<void*>(wua_dealloc)},
                           {Py_tp_methods, wua_methods},
                           {0, nullptr}};
PyType_Spec wua_spec = {"_ttt2game.Wua", sizeof(WuaObject), 0, Py_TPFLAGS_DEFAULT, wua_slots};
PyModuleDef game_module = {PyModuleDef_HEAD_INIT, "_ttt2game", nullptr, -1, nullptr, nullptr, nullptr, nullptr, nullptr};

PyObject* init_game() {
    PyObject* m = PyModule_Create(&game_module);
    PyObject* type = m ? PyType_FromSpec(&wua_spec) : nullptr;
    if (!type || PyModule_AddObjectRef(m, "Wua", type) != 0) {
        Py_XDECREF(type);
        Py_XDECREF(m);
        return nullptr;
    }
    Py_DECREF(type);
    return m;
}

// ------------------------------------------------------------------------------------------------ Python

std::string own_path() {
    std::string path(4096, '\0');
    const ssize_t n = readlink("/proc/self/exe", path.data(), path.size());
    path.resize(n > 0 ? static_cast<size_t>(n) : 0);
    return path;
}

int python_failed(const PyStatus& status) {
    std::printf("@error the importer did not start: %s\n", status.err_msg ? status.err_msg : "?");
    std::fflush(stdout);
    return 1;
}

// ttt2_phone.main(args): its exit code.
int run_python(const std::vector<std::string>& args) {
    // ($TTT2_PACKMAKER_ZIP: a test's own modules.)
    const char* zip = std::getenv("TTT2_PACKMAKER_ZIP");
    const std::string modules = zip ? zip : own_path();
    PyImport_AppendInittab("numpy._core._multiarray_umath", PyInit__multiarray_umath);
    PyImport_AppendInittab("numpy.linalg._umath_linalg", PyInit__umath_linalg);
    PyImport_AppendInittab("numpy.fft._pocketfft_umath", PyInit__pocketfft_umath);
    PyImport_AppendInittab("PIL._imaging", PyInit__imaging);
    PyImport_AppendInittab("_ttt2game", init_game);
    PyPreConfig before;
    PyPreConfig_InitIsolatedConfig(&before);
    before.utf8_mode = 1;
    PyStatus status = Py_PreInitialize(&before);
    if (PyStatus_Exception(status)) return python_failed(status);
    PyConfig config;
    PyConfig_InitIsolatedConfig(&config);
    config.site_import = 0;
    config.write_bytecode = 0;
    config.use_hash_seed = 1;
    config.hash_seed = 0;
    config.install_signal_handlers = 0;
    config.module_search_paths_set = 1;
    wchar_t* path = Py_DecodeLocale(modules.c_str(), nullptr);
    status = path ? PyWideStringList_Append(&config.module_search_paths, path) : PyStatus_NoMemory();
    if (!PyStatus_Exception(status)) status = PyConfig_SetString(&config, &config.program_name, L"ttt2-packmaker");
    // (Named: without sys.executable Python on Android takes itself for one inside an app's process, and what it says
    // goes to the system's log in place of our output.)
    if (!PyStatus_Exception(status)) status = PyConfig_SetString(&config, &config.executable, L"/ttt2-packmaker");
    if (!PyStatus_Exception(status)) status = Py_InitializeFromConfig(&config);
    PyMem_RawFree(path);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) return python_failed(status);
    int code = 1;
    PyObject* module = PyImport_ImportModule("ttt2_phone");
    PyObject* list = module ? PyList_New(0) : nullptr;
    for (size_t i = 0; list && i < args.size(); ++i) {
        PyObject* s = PyUnicode_DecodeFSDefault(args[i].c_str());
        if (!s || PyList_Append(list, s) != 0) Py_CLEAR(list);
        Py_XDECREF(s);
    }
    PyObject* answer = list ? PyObject_CallMethod(module, "main", "O", list) : nullptr;
    if (answer && PyLong_Check(answer)) {
        code = static_cast<int>(PyLong_AsLong(answer));
    } else if (PyErr_ExceptionMatches(PyExc_SystemExit)) {
        // (stopped by a signal: signals.py's SystemExit(128 + the signal))
        PyObject* raised = PyErr_GetRaisedException();
        PyObject* value = PyObject_GetAttrString(raised, "code");
        code = value && PyLong_Check(value) ? static_cast<int>(PyLong_AsLong(value)) : 1;
        Py_XDECREF(value);
        Py_XDECREF(raised);
    } else if (PyErr_Occurred()) {
        PyErr_Print();
        std::printf("@error the importer failed\n");
    }
    Py_XDECREF(answer);
    Py_XDECREF(list);
    Py_XDECREF(module);
    if (Py_FinalizeEx() < 0 && !code) code = 1;
    std::fflush(stdout);
    return code;
}

std::atomic<bool> g_stop{false};
std::atomic<int> g_signal{0};

void on_signal(int s) {
    if (!g_signal.load()) g_signal = s;
    g_stop = true;
}

} // namespace

int main(int argc, char** argv) {
    if (const char* lang = std::getenv("TTT2_TEXT_LANGUAGE")) launcher::i18n::set_language(lang);
    const std::vector<std::string> args(argv + 1, argv + argc);
    if (args.empty() || (args[0] != "check" && args[0] != "add")) {
        std::fputs("usage: ttt2-packmaker check --disc NAME PATH ...\n"
                   "       ttt2-packmaker add FIGHTER... [--disc NAME PATH]... --game GAME --out FOLDER\n", stderr);
        return 2;
    }
    const int code = run_python(args);
    if (code != 0 || args[0] == "check") return code;

    // The pack is in place: what the added fighters share, made again with it (and @done).
    for (int s : {SIGTERM, SIGHUP, SIGINT}) std::signal(s, on_signal);
    fighters::ImportOptions o;
    for (size_t i = 1; i < args.size(); ++i) {
        if (args[i] == "--disc") i += 2;
        else if (args[i] == "--game" && i + 1 < args.size()) o.game = args[++i];
        else if (args[i] == "--out" && i + 1 < args.size()) o.out = args[++i];
        else o.names.push_back(args[i]);
    }
    o.stop = &g_stop;
    o.line = [](const std::string& line) {
        std::printf("%s\n", line.c_str());
        std::fflush(stdout);
    };
    const int shared = fighters::only_shared(o);
    return g_signal.load() ? 128 + g_signal.load() : shared;
}
