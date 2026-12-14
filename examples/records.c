#include <stdio.h>

/* Count non-negative integer records. A negative record is invalid. */
int count_records(const char *path) {
    FILE *fp = fopen(path, "r");
    if (fp == NULL)
        return -1;

    int value, count = 0;
    while (fscanf(fp, "%d", &value) == 1) {
        if (value < 0)
            return -2;
        ++count;
    }
    fclose(fp);
    return count;
}
