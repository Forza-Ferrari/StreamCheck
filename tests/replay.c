/* Run both versions with identical input. Count outstanding streams at return. */
#include <stdio.h>

static FILE *outstanding;

static FILE *record_open(const char *path, const char *mode) {
    outstanding = fopen(path, mode);
    return outstanding;
}

static int record_close(FILE *fp) {
    outstanding = NULL;
    return fclose(fp);
}

#define fopen record_open
#define fclose record_close
#define count_records original
#include "../examples/records.c"
#undef count_records
#define count_records fixed
#include "../examples/records_fixed.c"
#undef count_records
#undef fopen
#undef fclose

static int run(const char *label, int (*count)(const char *), const char *path,
               int expected, int expected_open) {
    int value = count(path);
    int pending = outstanding != NULL;
    printf("%-9s %-12s result=%2d open=%d\n", label, path, value, pending);
    if (outstanding) record_close(outstanding);
    return value != expected || pending != expected_open;
}

int main(void) {
    int errors = 0;
    errors += run("original", original, "missing.txt", -1, 0);
    errors += run("fixed", fixed, "missing.txt", -1, 0);
    errors += run("original", original, "valid.txt", 3, 0);
    errors += run("fixed", fixed, "valid.txt", 3, 0);
    errors += run("original", original, "negative.txt", -2, 1);
    errors += run("fixed", fixed, "negative.txt", -2, 0);
    return errors != 0;
}
