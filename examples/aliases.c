#include <stdio.h>

static void close_input(FILE *stream) {
    if (stream)
        fclose(stream);
}

static int first_byte(const char *path) {
    FILE *fp = fopen(path, "rb");
    if (!fp)
        return EOF;
    FILE *other = fp;
    int value = fgetc(fp);
    close_input(other);
    return value;
}
