#include <stdio.h>

int count_records(const char *path) {
    FILE *fp = fopen(path, "r");
    if (fp == NULL)
        return -1;

    int value, count = 0;
    while (fscanf(fp, "%d", &value) == 1) {
        if (value < 0) {
            count = -2;
            goto cleanup;
        }
        ++count;
    }
cleanup:
    fclose(fp);
    return count;
}
