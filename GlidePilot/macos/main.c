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
    if (snprintf(base, sizeof(base), "%s/../Resources", exe) >= sizeof(base)
            || !realpath(base, resources)) return 1;
    if (snprintf(library, sizeof(library), "%s/runtime/lib/libpython3.12.dylib", resources) >= sizeof(library)
            || snprintf(base, sizeof(base), "%s/runtime/bin/python3.12", resources) >= sizeof(base)) return 1;
    void *handle = dlopen(library, RTLD_NOW | RTLD_GLOBAL);
    if (!handle) { fprintf(stderr, "%s\n", dlerror()); return 1; }
    int (*python)(int, char **) = dlsym(handle, "Py_BytesMain");
    if (!python) return 1;
    char *args[] = {base, "-I", "-B", "-c",
        "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
        "import app; app.main()", resources, NULL};
    if (argc == 2 && !strcmp(argv[1], "--span-safari")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import app_check; app_check.run('Safari',span=True)";
    }
    if (argc == 2 && !strcmp(argv[1], "--span-textedit")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import app_check; app_check.run('TextEdit',span=True)";
    }
    if (argc == 2 && !strcmp(argv[1], "--check-safari")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import app_check; app_check.run('Safari')";
    }
    if (argc == 2 && !strcmp(argv[1], "--check-textedit")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import app_check; app_check.run('TextEdit')";
    }
    if (argc == 2 && !strcmp(argv[1], "--request-screen")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import app_check; app_check.request_permission('screen')";
    }
    if (argc == 2 && !strcmp(argv[1], "--request-control")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import app_check; app_check.request_permission('control')";
    }
    if (argc == 2 && !strcmp(argv[1], "--request-microphone")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import app_check; app_check.request_permission('microphone')";
    }
    if (argc == 5 && !strcmp(argv[1], "--check-visual-entry")) {
        char *check[] = {base, "-I", "-B", "-c",
            "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
            "import app_check; app_check.check_entry(*sys.argv[2:])",
            resources, argv[2], argv[3], argv[4], NULL};
        return python(9, check);
    }
    if (argc == 2 && !strcmp(argv[1], "--check-permissions")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import app_check; app_check.run('Permissions')";
    }
    if (argc == 2 && !strcmp(argv[1], "--desktop-check")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import desktop_check; desktop_check.run()";
    }
    if (argc == 2 && !strcmp(argv[1], "--check-chatgpt")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import app; app.main(check_chatgpt=True)";
    }
    if (argc == 2 && !strcmp(argv[1], "--smoke-test")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import Quartz, ApplicationServices, AppKit, gui_smoke; gui_smoke.run()";
    }
    if (argc == 2 && !strcmp(argv[1], "--voice-test")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import voice_smoke; voice_smoke.run()";
    }
    if (argc == 2 && !strcmp(argv[1], "--chat")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import app; app.main(select_chatgpt=True)";
    }
    if (argc == 2 && !strcmp(argv[1], "--voice-safari")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import app_check; app_check.run('Safari',voice=True)";
    }
    if (argc == 2 && !strcmp(argv[1], "--voice-textedit")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import app_check; app_check.run('TextEdit',voice=True)";
    }
    if (argc == 2 && !strcmp(argv[1], "--mic-test")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import mic_check; mic_check.run()";
    }
    if (argc == 2 && !strcmp(argv[1], "--check-video-grid")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import playback_check; playback_check.run()";
    }
    if (argc == 2 && !strcmp(argv[1], "--check-youtube")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import safari_playback; safari_playback.run()";
    }
    if (argc == 2 && !strcmp(argv[1], "--check-calculator")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import calculator_check; calculator_check.run()";
    }
    if (argc == 2 && !strcmp(argv[1], "--check-windows")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import window_check; window_check.run()";
    }
    if (argc == 2 && !strcmp(argv[1], "--check-displays")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import panel_check; panel_check.run()";
    }
    if (argc == 2 && !strcmp(argv[1], "--check-inbox")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import inbox_check; inbox_check.run()";
    }
    if (argc == 2 && !strcmp(argv[1], "--check-displays")) {
        args[4] = "import sys, os; sys.path.insert(0, os.path.join(sys.argv[1], 'pilot')); "
                  "import panel_check; panel_check.run()";
    }
    return python(6, args);
}
