/* Run the private CPython distribution in the application process. */
#include <dlfcn.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <limits.h>

int main(int argc, char **argv) {
    char exe[PATH_MAX], resources[PATH_MAX], base[PATH_MAX], library[PATH_MAX];
    uint32_t size = sizeof(exe);
    if (_NSGetExecutablePath(exe, &size) != 0) return 1;
    char *end = strrchr(exe, '/');
    if (!end) return 1;
    *end = 0;
    if (snprintf(base, sizeof(base), "%s/../../../../Resources", exe) >= sizeof(base)
            || !realpath(base, resources)) return 1;
    if (snprintf(library, sizeof(library), "%s/runtime/lib/libpython3.12.dylib", resources) >= sizeof(library)
            || snprintf(base, sizeof(base), "%s/runtime/bin/python3.12", resources) >= sizeof(base)) return 1;
    void *handle = dlopen(library, RTLD_NOW | RTLD_GLOBAL);
    if (!handle) { fprintf(stderr, "%s\n", dlerror()); return 1; }
    int (*python)(int, char **) = dlsym(handle, "Py_BytesMain");
    if (!python) return 1;
    if (argc < 2) return 1;
    char *args[] = {base, "-I", "-B", "-c",
        "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); import testpad", resources, argv[1], NULL};
    return python(7, args);
}
