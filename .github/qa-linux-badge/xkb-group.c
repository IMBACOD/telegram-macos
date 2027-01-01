/* Native X server group change, no fabricated app events. */
#include <X11/Xlib.h>
#include <X11/XKBlib.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    Display *display = XOpenDisplay(NULL);
    if (!display) return 3;
    int result = 0;
    XkbStateRec state;
    if (strcmp(argv[1], "get") != 0) {
        char *end = NULL;
        long group = strtol(argv[1], &end, 10);
        if (!end || *end || group < 0 || group > 3) { result = 2; goto done; }
        if (!XkbLockGroup(display, XkbUseCoreKbd, (unsigned int)group)) {
            result = 4;
            goto done;
        }
        XSync(display, False);
        if (XkbGetState(display, XkbUseCoreKbd, &state) != Success ||
            state.group != group) { result = 5; goto done; }
    }
    if (XkbGetState(display, XkbUseCoreKbd, &state) != Success) {
        result = 6;
        goto done;
    }
    printf("%u\n", (unsigned int)state.group);
done:
    XCloseDisplay(display);
    return result;
}
